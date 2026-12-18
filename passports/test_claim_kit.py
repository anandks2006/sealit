import io
from datetime import timedelta

from django.test import Client, TestCase
from django.utils import timezone
from pypdf import PdfReader

from accounts.models import User
from products.models import Product, ProductIdentifier
from warranties.models import Warranty

NASTY = 'Tom & Jerry <b>x</b> <script>1</script> "q" <unclosed'


class ClaimKitHostileInputTests(TestCase):
    def test_markup_like_text_does_not_break_or_vanish(self):
        user = User.objects.create_user("o@x.com", "pw-Aa1!xyz", display_name=NASTY)
        product = Product.objects.create(owner=user, name=NASTY, brand="A<B", model="C&D", manufacturer="<M>")
        ProductIdentifier.objects.create(product=product, identifier_type="SERIAL", identifier_value="S<1>&2")
        today = timezone.localdate()
        Warranty.objects.create(product=product, provider=NASTY, claim_contact="<c@x.com>", terms=NASTY, exclusions="a < b & c",
                                start_date=today - timedelta(days=5), end_date=today + timedelta(days=100))
        c = Client()
        c.force_login(user)
        r = c.get(f"/api/products/{product.pk}/claim-kit.pdf", {"issue": NASTY})
        self.assertEqual(r.status_code, 200)
        text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(b"".join(r.streaming_content))).pages)
        for needle in ("Tom & Jerry", "<b>x</b>", "<unclosed", "S<1>&2", "<c@x.com>", "a < b & c"):
            self.assertIn(needle, text)

    def test_passport_and_snapshot_pdfs_survive_markup_like_text(self):
        user = User.objects.create_user("p@x.com", "pw-Aa1!xyz", display_name=NASTY)
        product = Product.objects.create(owner=user, name=NASTY, brand="A<B", model="C&D")
        ProductIdentifier.objects.create(product=product, identifier_type="SERIAL", identifier_value="S<1>&2")
        c = Client()
        c.force_login(user)
        for url in (f"/api/products/{product.pk}/passport.pdf", "/api/insurance-snapshot.pdf"):
            r = c.get(url)
            self.assertEqual(r.status_code, 200, url)
            text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(b"".join(r.streaming_content))).pages)
            self.assertIn("Tom & Jerry", text, url)
