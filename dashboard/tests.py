from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from products.models import Product
from warranties.models import Warranty

RECEIPT = """TechWorld
Invoice No: INV-E2E
Date: 2026-12-01
Laptop Stand x1  450.00
USB Hub x1  300.00
Subtotal: 750.00
Grand Total: 750.00 USD
"""


class DashboardTests(TestCase):
    def test_dashboard_isolated_per_user(self):
        user = User.objects.create_user(email="ada@example.com", password="x" * 12)
        other = User.objects.create_user(email="bob@example.com", password="x" * 12)
        Product.objects.create(owner=user, name="Mine")
        Product.objects.create(owner=other, name="Theirs")
        self.client.force_login(user)
        response = self.client.get(reverse("dashboard:home"))
        self.assertContains(response, "Mine")
        self.assertNotContains(response, "Theirs")


class EndToEndWorkflowTests(TestCase):
    """PRD 13.4 complete scenario."""

    def test_full_lifecycle(self):
        # 1. Register
        response = self.client.post(reverse("accounts:register"), {
            "email": "flow@example.com", "display_name": "Flow",
            "password1": "Str0ng!Passw0rd", "password2": "Str0ng!Passw0rd",
        })
        self.assertRedirects(response, reverse("dashboard:home"))
        user = User.objects.get(email="flow@example.com")

        # 2-3. Upload receipt text (SMS paste) -> auto local extraction
        self.client.post(reverse("evidence:create"), {
            "title": "Shop SMS", "evidence_type": "PURCHASE_INVOICE",
            "source_type": "SMS_PASTE", "raw_text": RECEIPT,
        })
        from evidence.models import EvidenceItem

        evidence = EvidenceItem.objects.get(owner=user)
        self.assertEqual(evidence.processing_status, "NEEDS_REVIEW")

        # 4-6. Review, correct, accept -> create purchase + first product
        self.client.post(reverse("evidence:review", args=[evidence.pk]), {
            "action": "accept", "evidence_type": "PURCHASE_INVOICE",
            "retailer": "TechWorld", "invoice_number": "INV-E2E",
            "purchase_date": "2026-12-01", "currency": "USD", "total": "750.00",
            "create_purchase": "on", "new_product_name": "Laptop Stand",
        })
        from purchases.models import Purchase

        purchase = Purchase.objects.get(owner=user, invoice_number="INV-E2E")
        self.assertEqual(purchase.items.count(), 2)
        first_product = Product.objects.get(owner=user, name="Laptop Stand")

        # 7. Register second product from same purchase, link its item
        self.client.post(reverse("products:create"), {"name": "USB Hub", "acquisition_type": "PURCHASED_NEW"})
        second_product = Product.objects.get(owner=user, name="USB Hub")
        free_item = purchase.items.filter(product__isnull=True).first()
        free_item.product = second_product
        free_item.save()

        # 9. Warranty
        self.client.post(reverse("warranties:create"), {
            "product": first_product.pk, "provider": "TechWorld", "coverage_type": "SELLER",
            "start_date": "2026-12-01", "end_date": (timezone.localdate() + timedelta(days=365)).isoformat(),
        })
        self.assertTrue(Warranty.objects.filter(product=first_product).exists())

        # 10. Service record
        self.client.post(reverse("servicing:create"), {
            "product": first_product.pk, "service_type": "CLEANING",
            "service_date": "2026-12-05", "provider": "CleanCo", "currency": "USD",
        })

        # 11-12. Passport + PDF
        response = self.client.get(reverse("passports:page", args=[first_product.pk]))
        self.assertContains(response, "Laptop Stand")
        response = self.client.post(reverse("passports:pdf", args=[first_product.pk]), {"sections": ["identity", "warranty"]})
        body = b"".join(response.streaming_content)
        self.assertTrue(body.startswith(b"%PDF"))

        # 13-14. Share link + access
        from sharing.models import ShareLink

        link, raw = ShareLink.create_for(product=first_product, owner=user, permissions=["identity"])
        url = reverse("sharing:public_link", args=[raw])
        self.assertEqual(self.client.get(url).status_code, 200)

        # 15-16. Revoke -> denied
        self.client.force_login(user)
        self.client.post(reverse("sharing:revoke_link", args=[link.pk]))
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 404)


class MissingInfoCountTests(TestCase):
    def test_missing_count_covers_all_products_not_just_the_first_50(self):
        user = User.objects.create_user(email="m@example.com", password="x" * 12)
        Product.objects.bulk_create([Product(owner=user, name=f"P{i}") for i in range(60)])
        self.client.force_login(user)
        response = self.client.get(reverse("dashboard:home"))
        self.assertEqual(response.context["missing_count"], 60)
        self.assertEqual(len(response.context["missing_products"]), 8)


class AttentionAndClaimKitTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="a@example.com", password="x" * 12)
        self.other = User.objects.create_user(email="b@example.com", password="x" * 12)
        self.product = Product.objects.create(owner=self.user, name="Fridge", brand="Bosch")
        self.client.force_login(self.user)

    def test_dashboard_surfaces_expiring_warranty_and_unprotected_products(self):
        Warranty.objects.create(product=self.product, provider="Bosch",
                                end_date=timezone.localdate() + timedelta(days=5))
        Product.objects.create(owner=self.user, name="Kettle")
        response = self.client.get(reverse("dashboard:home"))
        texts = [a["text"] for a in response.context["attention"]]
        self.assertTrue(any("Fridge: warranty ends in 5 days" in t for t in texts))
        self.assertTrue(any("1 product with no warranty recorded" in t for t in texts))
        self.assertContains(response, "Scan a receipt")

    def test_claim_kit_shows_coverage_and_message(self):
        from products.models import ProductIdentifier

        ProductIdentifier.objects.create(product=self.product, identifier_value="SN-123")
        Warranty.objects.create(product=self.product, provider="Bosch", reference_number="REF-9",
                                end_date=timezone.localdate() + timedelta(days=100))
        response = self.client.get(reverse("products:claim_kit", args=[self.product.pk]))
        self.assertContains(response, "REF-9")
        self.assertContains(response, "SN-123")
        self.assertContains(response, "I&#x27;d like to make a warranty claim")

    def test_claim_kit_without_coverage_does_not_crash_and_is_owner_only(self):
        url = reverse("products:claim_kit", args=[self.product.pk])
        self.assertContains(self.client.get(url), "No active coverage on record")
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)
