from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from products.models import Product
from warranties.models import Warranty


class PassportTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="ada@example.com", password="x" * 12)
        self.other = User.objects.create_user(email="bob@example.com", password="x" * 12)
        self.product = Product.objects.create(owner=self.user, name="Camera", brand="Canon", model="R50")
        self.client.force_login(self.user)

    def test_passport_page_shows_sections_and_missing_honestly(self):
        Warranty.objects.create(product=self.product, provider="Canon", end_date=timezone.localdate() + timedelta(days=300))
        response = self.client.get(reverse("passports:page", args=[self.product.pk]))
        self.assertContains(response, "Camera")
        self.assertContains(response, "Not recorded")  # identifiers missing, stated plainly
        self.assertContains(response, "Active")

    def test_pdf_contains_only_selected_sections(self):
        response = self.client.post(reverse("passports:pdf", args=[self.product.pk]), {"sections": ["identity"]})
        self.assertEqual(response.status_code, 200)
        body = b"".join(response.streaming_content) if hasattr(response, "streaming_content") else response.content
        self.assertTrue(body.startswith(b"%PDF"))
        import io

        from pypdf import PdfReader

        text = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(body)).pages)
        self.assertIn("Product identity", text)
        self.assertNotIn("Ownership history", text)

    def test_pdf_with_qr_passport_link_generates(self):
        from passports.pdf import generate_passport_pdf

        buffer = generate_passport_pdf(
            self.product, ["identity"], passport_url="http://sealit.local/passports/1/"
        )
        body = buffer.read()
        self.assertTrue(body.startswith(b"%PDF"))
        self.assertGreater(len(body), 2000)  # QR image embedded adds weight

    def test_cross_user_passport_404(self):
        self.assertEqual(self.client.get(reverse("passports:page", args=[self.product.pk])).status_code, 200)  # own is fine
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("passports:page", args=[self.product.pk])).status_code, 404)
