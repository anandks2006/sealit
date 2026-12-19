import json

from django.test import TestCase

from accounts.models import User

from .models import Product, ProductIdentifier
from .services import product_health


class ProductTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="ada@example.com", password="x" * 12)
        self.other = User.objects.create_user(email="bob@example.com", password="x" * 12)
        self.client.force_login(self.user)

    def test_create_product_without_invoice_or_serial(self):
        response = self.client.post("/api/products/", json.dumps({"name": "Desk Lamp", "brand": "IKEA"}),
                                    content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        product = Product.objects.get(owner=self.user)
        self.assertEqual(product.name, "Desk Lamp")

    def test_identical_models_are_separate_products(self):
        Product.objects.create(owner=self.user, name="Mouse", brand="Logi", model="M331")
        Product.objects.create(owner=self.user, name="Mouse", brand="Logi", model="M331")
        self.assertEqual(Product.objects.filter(owner=self.user, name="Mouse").count(), 2)

    def test_multiple_identifiers_and_archive_preserves_record(self):
        product = Product.objects.create(owner=self.user, name="Phone")
        ProductIdentifier.objects.create(product=product, identifier_type="SERIAL", identifier_value="SN1")
        ProductIdentifier.objects.create(product=product, identifier_type="IMEI", identifier_value="123456789012345")
        self.assertEqual(product.identifiers.count(), 2)
        product.archive()
        product.refresh_from_db()
        self.assertTrue(product.is_archived)
        self.assertIsNotNone(product.archived_at)
        self.assertEqual(Product.objects.filter(pk=product.pk).count(), 1)

    def test_cross_user_detail_and_photo_404(self):
        product = Product.objects.create(owner=self.other, name="Secret")
        self.assertEqual(self.client.get(f"/api/products/{product.pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/products/{product.pk}/photo/").status_code, 404)

    def test_search_matches_serial_number(self):
        product = Product.objects.create(owner=self.user, name="Laptop")
        ProductIdentifier.objects.create(product=product, identifier_type="SERIAL", identifier_value="SN-9911")
        response = self.client.get("/api/products/", {"q": "SN-9911"})
        self.assertEqual([r["name"] for r in response.json()["results"]], ["Laptop"])

    def test_missing_photo_file_returns_404_not_500(self):
        product = Product.objects.create(owner=self.user, name="Ghost photo")
        product.image.name = "product_images/does-not-exist.png"  # DB points at a missing file
        product.save()
        response = self.client.get(f"/api/products/{product.pk}/photo/")
        self.assertEqual(response.status_code, 404)

    def test_health_score_full_and_bare(self):
        from datetime import timedelta

        from django.utils import timezone

        from purchases.models import Purchase, PurchaseItem
        from servicing.models import ServiceRecord
        from warranties.models import Warranty

        bare = Product.objects.create(owner=self.user, name="Bare")
        self.assertEqual(product_health(bare)["score"], 0)

        from catalog.models import ProductCategory

        full = Product.objects.create(
            owner=self.user, name="Full", category=ProductCategory.objects.first(),
            acquisition_date=timezone.localdate() - timedelta(days=30))
        full.image.save("x.jpg", __import__("django.core.files.base", fromlist=["ContentFile"]).ContentFile(b"x"), save=False)
        full.save()
        ProductIdentifier.objects.create(product=full, identifier_type="SERIAL", identifier_value="S1")
        purchase = Purchase.objects.create(owner=self.user, retailer_name="Shop")
        PurchaseItem.objects.create(purchase=purchase, product=full, description="Full")
        Warranty.objects.create(product=full, provider="Maker", end_date=timezone.localdate() + timedelta(days=300))
        ServiceRecord.objects.create(product=full, service_date=timezone.localdate(), service_type="REPAIR")
        health = product_health(full)
        self.assertEqual(health["score"], 100, health)
        self.assertEqual(health["missing"], [])

        # API detail exposes the breakdown for the ring UI
        data = self.client.get(f"/api/products/{full.pk}/").json()
        self.assertEqual(data["health"], 100)
        self.assertEqual(data["health_detail"]["missing"], [])

    def test_location_field_create_search_and_update(self):
        import json

        r = self.client.post("/api/products/", json.dumps({"name": "Drill", "location": "Garage shelf 2"}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["location"], "Garage shelf 2")
        found = self.client.get("/api/products/", {"q": "Garage shelf"}).json()["results"]
        self.assertEqual([p["name"] for p in found], ["Drill"])
        pid = r.json()["id"]
        moved = self.client.post(f"/api/products/{pid}/", json.dumps({"location": "Hall cupboard"}),
                                 content_type="application/json")
        self.assertEqual(moved.status_code, 200, moved.content)
        self.assertEqual(moved.json()["location"], "Hall cupboard")

    def test_lend_and_return_lifecycle(self):
        import json
        from datetime import timedelta

        from django.utils import timezone

        product = Product.objects.create(owner=self.user, name="Drill")
        r = self.client.post(f"/api/products/{product.pk}/lend/",
                             json.dumps({"to": "Rahul", "return_due": str(timezone.localdate() + timedelta(days=7))}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["is_lent"])
        # double-lend refused
        again = self.client.post(f"/api/products/{product.pk}/lend/", json.dumps({"to": "Sam"}),
                                 content_type="application/json")
        self.assertEqual(again.status_code, 400)
        # other user cannot lend/return it
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(f"/api/products/{product.pk}/return/", {},
                                          content_type="application/json").status_code, 404)
        self.client.force_login(self.user)
        back = self.client.post(f"/api/products/{product.pk}/return/", {}, content_type="application/json")
        self.assertEqual(back.status_code, 200)
        self.assertFalse(back.json()["is_lent"])

    def test_identifier_add_and_duplicate_warning(self):
        p1 = Product.objects.create(owner=self.user, name="A")
        p2 = Product.objects.create(owner=self.user, name="B")
        r1 = self.client.post(f"/api/products/{p1.pk}/identifiers/",
                              json.dumps({"identifier_type": "SERIAL", "identifier_value": "DUP1"}),
                              content_type="application/json")
        self.assertEqual(r1.status_code, 201, r1.content)
        self.assertFalse(r1.json()["duplicate_warning"])
        r2 = self.client.post(f"/api/products/{p2.pk}/identifiers/",
                              json.dumps({"identifier_type": "SERIAL", "identifier_value": "DUP1"}),
                              content_type="application/json")
        self.assertTrue(r2.json()["duplicate_warning"])  # saved anyway, warned only
        self.assertEqual(p2.identifiers.count(), 1)
