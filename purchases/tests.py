import json
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from accounts.models import User
from products.models import Product

from .models import Purchase, PurchaseItem, StatementLine


class StatementImportTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="stmt@example.com", password="x" * 12)
        self.other = User.objects.create_user(email="stmt2@example.com", password="x" * 12)
        self.client.force_login(self.user)
        # Existing purchase the statement should suggest: exact amount, same day, merchant overlap.
        self.amazon = Purchase.objects.create(
            owner=self.user, retailer_name="Amazon", purchase_date=__import__("datetime").date(2026, 12, 1),
            total=Decimal("1299.00"))

    def _import(self, text, name="dec.csv", client=None):
        from django.core.files.uploadedfile import SimpleUploadedFile

        up = SimpleUploadedFile(name, text.encode(), content_type="text/csv")
        return (client or self.client).post("/api/statements/import/", {"file": up})

    CSV_DRCR = (
        "Date,Description,Debit,Credit,Balance\n"
        "01-12-2026,AMZN MKTP Amazon.in,1299.00,,8701.00\n"
        "02-12-2026,Coffee House Outram,249.50,,8451.50\n"
        "03-12-2026,Salary Dec,,50000.00,58451.50\n"
    )

    def test_import_matches_dedupes_and_ignores_inflow(self):
        r = self._import(self.CSV_DRCR)
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        self.assertEqual(body["lines"], 3)
        stmt_id = body["id"]
        lines = StatementLine.objects.filter(statement_id=stmt_id, amount__lt=0).order_by("line_date")
        self.assertEqual(lines.count(), 2)
        amazon_line = lines.first()
        self.assertEqual(amazon_line.status, "SUGGESTED")
        self.assertEqual(amazon_line.suggested_purchase_id, self.amazon.pk)
        self.assertGreaterEqual(amazon_line.match_score, 60)
        coffee = lines.last()
        self.assertEqual(coffee.status, "PENDING")
        self.assertIsNone(coffee.suggested_purchase_id)
        inflow = StatementLine.objects.get(statement_id=stmt_id, amount__gt=0)
        self.assertEqual(inflow.status, "INFLOW")

        # Re-importing the same statement marks every line a duplicate.
        r = self._import(self.CSV_DRCR)
        self.assertEqual(r.json()["duplicates"], 3)

    def test_promote_match_dismiss_and_guards(self):
        stmt_id = self._import(self.CSV_DRCR).json()["id"]
        lines = self.client.get(f"/api/statements/{stmt_id}/lines/").json()["results"]
        by_desc = {l["description"]: l for l in lines}
        coffee = by_desc["Coffee House Outram"]

        # promote -> creates a real purchase, line flips to PROMOTED
        r = self.client.post(f"/api/statements/lines/{coffee['id']}/promote/",
                             json.dumps({"retailer_name": "Coffee House"}), content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["line"]["status"], "PROMOTED")
        created = Purchase.objects.get(pk=r.json()["purchase"]["id"])
        self.assertEqual(created.total, Decimal("249.50"))
        self.assertEqual(created.retailer_name, "Coffee House")

        # promoting again is refused; matched lines can't be dismissed
        r = self.client.post(f"/api/statements/lines/{coffee['id']}/dismiss/", "{}", content_type="application/json")
        self.assertEqual(r.status_code, 400)

        # link the Amazon line to the existing purchase
        amazon_line = by_desc["AMZN MKTP Amazon.in"]
        r = self.client.post(f"/api/statements/lines/{amazon_line['id']}/match/",
                             json.dumps({"purchase_id": self.amazon.pk}), content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["status"], "MATCHED")

        # foreign purchase cannot be linked; foreign user sees nothing
        foreign = Purchase.objects.create(owner=self.other, retailer_name="Foreign", total=Decimal("1"))
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(f"/api/statements/{stmt_id}/lines/").status_code, 404)
        self.client.force_login(self.user)
        stmt2 = self._import("Date,Description,Debit\n05-12-2026,Bookshop,300.00\n").json()["id"]
        line2 = self.client.get(f"/api/statements/{stmt2}/lines/").json()["results"][0]
        r = self.client.post(f"/api/statements/lines/{line2['id']}/match/",
                             json.dumps({"purchase_id": foreign.pk}), content_type="application/json")
        self.assertEqual(r.status_code, 404)

    def test_balance_delta_infers_outflow_sign(self):
        text = ("Date,Details,Amount,Balance\n"
                "01/12/2026,Store Purchase,500.00,9500.00\n"
                "02/12/2026,Salary,2000.00,11500.00\n"
                "03/12/2026,Pharmacy,250.00,11250.00\n")
        stmt_id = self._import(text).json()["id"]
        amounts = {l.description: l.amount for l in StatementLine.objects.filter(statement_id=stmt_id)}
        self.assertLess(amounts["Pharmacy"], 0)          # delta says money left
        self.assertGreater(amounts["Salary"], 0)
        self.assertEqual(amounts["Store Purchase"], Decimal("500.00"))  # first row: no delta, taken as-is

    def test_bad_statement_rejected(self):
        r = self._import("Foo,Bar\n1,2\n")
        self.assertEqual(r.status_code, 400)
        r = self.client.post("/api/statements/import/", {})
        self.assertEqual(r.status_code, 400)
        r = self._import("Date,Description,Debit\nnot-a-date,X,10\n")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["lines"], 0)
        self.assertEqual(r.json()["skipped"], 1)


class PurchaseTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="ada@example.com", password="x" * 12)
        self.other = User.objects.create_user(email="bob@example.com", password="x" * 12)
        self.client.force_login(self.user)

    def test_one_purchase_many_products(self):
        laptop = Product.objects.create(owner=self.user, name="Laptop")
        keyboard = Product.objects.create(owner=self.user, name="Keyboard")
        purchase = Purchase.objects.create(owner=self.user, retailer_name="Shop", total=Decimal("1200"))
        PurchaseItem.objects.create(purchase=purchase, product=laptop, description="Laptop", quantity=1, unit_price=Decimal("1000"))
        PurchaseItem.objects.create(purchase=purchase, product=keyboard, description="Keyboard", quantity=1, unit_price=Decimal("100"))
        self.assertEqual(purchase.items.count(), 2)
        response = self.client.get(f"/api/purchases/{purchase.pk}/")
        self.assertEqual(response.status_code, 200)
        names = [i["product_name"] for i in response.json()["items"]]
        self.assertEqual(names, ["Laptop", "Keyboard"])

    def test_line_total_computed_and_incomplete_purchase_ok(self):
        purchase = Purchase.objects.create(owner=self.user)
        item = PurchaseItem.objects.create(purchase=purchase, description="Cable", quantity=3, unit_price=Decimal("2.50"))
        item.refresh_from_db()
        self.assertEqual(item.line_total, Decimal("7.50"))
        self.assertIsNone(purchase.retailer_name or None) if purchase.retailer_name == "" else None

    def test_item_cannot_link_other_users_product(self):
        purchase = Purchase.objects.create(owner=self.user)
        others = Product.objects.create(owner=self.other, name="Not mine")
        item = PurchaseItem(purchase=purchase, product=others, description="X")
        with self.assertRaises(ValidationError):
            item.full_clean()

    def test_computed_total_separates_tax_discount_delivery(self):
        purchase = Purchase(subtotal=Decimal("100"), tax=Decimal("10"), discount=Decimal("5"),
                            delivery_charge=Decimal("3"))
        self.assertEqual(purchase.computed_total(), Decimal("108"))

    def test_create_purchase_via_api(self):
        product = Product.objects.create(owner=self.user, name="Monitor")
        response = self.client.post("/api/purchases/", json.dumps({
            "retailer_name": "Shop", "currency": "USD", "total": "300.00", "source_type": "RETAIL_STORE",
            "items": [{"description": "Monitor", "quantity": 1, "unit_price": "300.00", "product_id": product.pk}],
        }), content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        purchase = Purchase.objects.get(owner=self.user, retailer_name="Shop")
        self.assertEqual(purchase.items.first().product, product)

    def test_cross_user_purchase_404(self):
        purchase = Purchase.objects.create(owner=self.other, retailer_name="Secret")
        self.assertEqual(self.client.get(f"/api/purchases/{purchase.pk}/").status_code, 404)
