from datetime import date, timedelta

from django.test import Client, TestCase
from django.utils import timezone

from accounts.models import User
from purchases.models import Purchase, PurchaseItem
from passports.resale import _age, listing_text
from products.models import Product, ProductIdentifier
from servicing.models import ServiceRecord
from sharing.models import ShareLink
from warranties.models import Warranty


class ResaleTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("s@x.com", "pw-Aa1!xyz")
        today = timezone.localdate()
        self.product = Product.objects.create(owner=self.user, name="Camera", brand="Canon", model="R6",
                                              acquisition_date=today - timedelta(days=800))
        ProductIdentifier.objects.create(product=self.product, identifier_type="SERIAL", identifier_value="SECRET-SERIAL-1")
        purchase = Purchase.objects.create(owner=self.user, retailer_name="Shop", invoice_number="INV-SECRET", total="1999.00")
        PurchaseItem.objects.create(purchase=purchase, product=self.product, description="Camera")
        Warranty.objects.create(product=self.product, provider="Canon Care", start_date=today - timedelta(days=100),
                                end_date=today + timedelta(days=200))
        ServiceRecord.objects.create(product=self.product, service_date=today, service_type="REPAIR")
        self.c = Client()
        self.c.force_login(self.user)

    def test_age_text(self):
        self.assertEqual(_age(date(2024, 1, 15), date(2026, 3, 20)), "2 years 2 months")
        self.assertEqual(_age(date(2026, 3, 1), date(2026, 3, 20)), "0 months")

    def test_pack_has_link_and_leaks_no_financials(self):
        r = self.c.post(f"/api/products/{self.product.pk}/resale-pack/")
        self.assertEqual(r.status_code, 201)
        j = r.json()
        text = j["listing_text"]
        self.assertIn("Canon Camera R6", text)
        self.assertIn(j["url"], text)
        self.assertIn("Canon Care", text)
        for secret in ("1999", "INV-SECRET", "SECRET-SERIAL-1"):
            self.assertNotIn(secret, text)
        link = ShareLink.objects.get(pk=j["link_id"])
        self.assertEqual(set(link.permissions), set(j["shared"]))
        self.assertNotIn("purchase", link.permissions)
        self.assertNotIn("identifiers", link.permissions)
        self.assertIsNotNone(link.expires_at)

    def test_other_user_gets_404(self):
        other = Client()
        other.force_login(User.objects.create_user("o@x.com", "pw-Aa1!xyz"))
        self.assertEqual(other.post(f"/api/products/{self.product.pk}/resale-pack/").status_code, 404)
