from django.test import Client, TestCase

from accounts.models import User
from evidence.models import EvidenceExtraction
from evidence.services import create_evidence
from products.models import IdentifierType, Product, ProductIdentifier


class BarcodePrefillTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("a@x.com", "pw-Aa1!xyz")
        self.other = User.objects.create_user("b@x.com", "pw-Aa1!xyz")
        self.c = Client()
        self.c.force_login(self.user)
        self.item = create_evidence(self.user, title="r", evidence_type="PURCHASE_INVOICE",
                                    source_type="PASTED_TEXT", raw_text="total 5", uploads=[])
        self.item.transition("PROCESSING")
        EvidenceExtraction.objects.create(evidence_item=self.item, extraction_engine="t", extracted_data={"barcode": "8901234567890", "total": "5.00"})
        self.item.transition("NEEDS_REVIEW")

    def test_matches_own_product_by_barcode_only(self):
        mine = Product.objects.create(owner=self.user, name="Kettle")
        ProductIdentifier.objects.create(product=mine, identifier_type=IdentifierType.BARCODE, identifier_value="8901234567890")
        theirs = Product.objects.create(owner=self.other, name="Other")
        ProductIdentifier.objects.create(product=theirs, identifier_type=IdentifierType.BARCODE, identifier_value="8901234567890")
        got = self.c.get(f"/api/evidence/{self.item.pk}/").json()["suggested_product"]
        self.assertEqual((got["id"], got["matched_by"]), (mine.pk, "barcode"))

    def test_no_match_gives_none(self):
        self.assertIsNone(self.c.get(f"/api/evidence/{self.item.pk}/").json()["suggested_product"])

    def test_accept_registers_barcode_on_new_product(self):
        r = self.c.post(f"/api/evidence/{self.item.pk}/review/", {"evidence_type": "PURCHASE_INVOICE", "total": "5.00",
                        "create_purchase": True, "new_product_name": "Mixer"}, content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        product = Product.objects.get(owner=self.user, name="Mixer")
        self.assertTrue(product.identifiers.filter(identifier_type=IdentifierType.BARCODE, identifier_value="8901234567890").exists())


class ReturnWindowApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("w@x.com", "pw-Aa1!xyz")
        self.c = Client()
        self.c.force_login(self.user)

    def test_purchase_return_days_sets_deadline_and_today_lists_it(self):
        from datetime import date, timedelta

        from django.utils import timezone

        bought = timezone.localdate() - timedelta(days=25)
        r = self.c.post("/api/purchases/", {"retailer_name": "Shop", "purchase_date": bought.isoformat(), "return_days": 30},
                        content_type="application/json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["return_by"], (bought + timedelta(days=30)).isoformat())
        today = self.c.get("/api/today/").json()
        self.assertEqual([x["days"] for x in today["returns"]], [5])

    def test_absurd_return_days_ignored(self):
        r = self.c.post("/api/purchases/", {"purchase_date": "2025-01-01", "return_days": 9999}, content_type="application/json")
        self.assertIsNone(r.json()["return_by"])
