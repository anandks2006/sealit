from django.test import TestCase
from django.urls import reverse

from accounts.models import User

from .models import Product, ProductIdentifier


class ProductTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="ada@example.com", password="x" * 12)
        self.other = User.objects.create_user(email="bob@example.com", password="x" * 12)
        self.client.force_login(self.user)

    def test_create_product_without_invoice_or_serial(self):
        response = self.client.post(reverse("products:create"), {
            "name": "Desk Lamp", "brand": "IKEA", "acquisition_type": "GIFT",
        })
        self.assertEqual(response.status_code, 302)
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
        self.client.post(reverse("products:archive", args=[product.pk]))
        product.refresh_from_db()
        self.assertTrue(product.is_archived)
        self.assertIsNotNone(product.archived_at)
        self.assertEqual(Product.objects.filter(pk=product.pk).count(), 1)

    def test_cross_user_detail_edit_photo_404(self):
        product = Product.objects.create(owner=self.other, name="Secret")
        for url in [
            reverse("products:detail", args=[product.pk]),
            reverse("products:edit", args=[product.pk]),
            reverse("products:photo", args=[product.pk]),
        ]:
            self.assertEqual(self.client.get(url).status_code, 404, url)

    def test_search_matches_serial_number(self):
        product = Product.objects.create(owner=self.user, name="Laptop")
        ProductIdentifier.objects.create(product=product, identifier_type="SERIAL", identifier_value="SN-9911")
        response = self.client.get(reverse("products:list"), {"q": "SN-9911"})
        self.assertContains(response, "Laptop")

    def test_missing_photo_file_returns_404_not_500(self):
        product = Product.objects.create(owner=self.user, name="Ghost photo")
        product.image.name = "product_images/does-not-exist.png"  # DB points at a missing file
        product.save()
        response = self.client.get(reverse("products:photo", args=[product.pk]))
        self.assertEqual(response.status_code, 404)

    def test_identifier_add_and_duplicate_warning(self):
        p1 = Product.objects.create(owner=self.user, name="A")
        p2 = Product.objects.create(owner=self.user, name="B")
        self.client.post(reverse("products:identifier_add", args=[p1.pk]),
                         {"identifier_type": "SERIAL", "identifier_value": "DUP1"})
        response = self.client.post(reverse("products:identifier_add", args=[p2.pk]),
                                    {"identifier_type": "SERIAL", "identifier_value": "DUP1"}, follow=True)
        self.assertContains(response, "already has this identifier")
        self.assertEqual(p2.identifiers.count(), 1)  # saved anyway, warned only
