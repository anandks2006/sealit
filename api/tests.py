from django.test import Client, TestCase

from accounts.models import User
from products.models import Product


class ApiTests(TestCase):
    def setUp(self):
        self.a = User.objects.create_user("a@x.com", "pw-Aa1!xyz")
        self.b = User.objects.create_user("b@x.com", "pw-Aa1!xyz")
        self.p = Product.objects.create(owner=self.b, name="Secret")

    def test_requires_auth(self):
        for url in ("/api/today/", "/api/products/", "/api/warranties/"):
            self.assertEqual(self.client.get(url).status_code, 401)

    def test_login_scoping_and_create(self):
        c = Client(enforce_csrf_checks=True)
        c.get("/api/session/")
        tok = c.cookies["csrftoken"].value
        h = {"HTTP_X_CSRFTOKEN": tok, "content_type": "application/json"}
        self.assertEqual(c.post("/api/login/", {"email": "a@x.com", "password": "bad"}, **h).status_code, 400)
        self.assertEqual(c.post("/api/login/", {"email": "a@x.com", "password": "pw-Aa1!xyz"}, **h).status_code, 200)
        tok = c.cookies["csrftoken"].value
        h["HTTP_X_CSRFTOKEN"] = tok
        self.assertEqual(c.get(f"/api/products/{self.p.pk}/").status_code, 404)
        self.assertEqual(c.post("/api/products/", {"name": "Lamp"}, **h).status_code, 201)
        self.assertEqual([r["name"] for r in c.get("/api/products/").json()["results"]], ["Lamp"])
        self.assertEqual(c.get("/api/today/").json()["counts"]["products"], 1)
        self.assertEqual(c.post("/api/products/", {"name": "x"}, content_type="application/json").status_code, 403)


class EvidenceApiTests(TestCase):
    def setUp(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.u = User.objects.create_user("e@x.com", "pw-Aa1!xyz")
        self.o = User.objects.create_user("o@x.com", "pw-Aa1!xyz")
        self.c = Client()
        self.c.login(username="e@x.com", password="pw-Aa1!xyz")
        self.up = SimpleUploadedFile

    def test_text_evidence_to_accepted_with_product_and_warranty(self):
        r = self.c.post("/api/evidence/", {"raw_text": "TechWorld\nInvoice INV-1\nTotal 899.00\nDate 2026-01-05", "evidence_type": "PURCHASE_INVOICE"})
        self.assertEqual(r.status_code, 201, r.content)
        pk = r.json()["id"]
        self.assertEqual(r.json()["status"], "NEEDS_REVIEW")
        d = self.c.get(f"/api/evidence/{pk}/").json()
        self.assertIn("types", d)
        body = {"evidence_type": "PURCHASE_INVOICE", "retailer": "TechWorld", "purchase_date": "2026-01-05", "total": "899.00",
                "create_purchase": True, "new_product_name": "Camera", "warranty_months": 24}
        ok = self.c.post(f"/api/evidence/{pk}/review/", body, content_type="application/json")
        self.assertEqual(ok.status_code, 200, ok.content)
        self.assertEqual(ok.json()["warranty_end"], "2028-01-05")
        self.assertEqual(self.u.products.count(), 1)
        self.assertEqual(self.c.post(f"/api/evidence/{pk}/review/", body, content_type="application/json").status_code, 400)

    def test_scoping_and_validation(self):
        self.assertEqual(self.c.post("/api/evidence/", {}).status_code, 400)
        bad = self.up("x.jpg", b"not an image", content_type="image/jpeg")
        self.assertEqual(self.c.post("/api/evidence/", {"files": bad}).status_code, 400)
        r = self.c.post("/api/evidence/", {"raw_text": "Shop total 5"})
        pk = r.json()["id"]
        other = Client(); other.login(username="o@x.com", password="pw-Aa1!xyz")
        self.assertEqual(other.get(f"/api/evidence/{pk}/").status_code, 404)
        self.assertEqual(other.post(f"/api/evidence/{pk}/review/", {"action": "reject"}, content_type="application/json").status_code, 404)
        self.assertEqual(other.get("/api/evidence/").json()["results"], [])


class ApiPortedModulesTests(TestCase):
    """Endpoints added when the React app became the only frontend."""

    def setUp(self):
        self.u = User.objects.create_user("m@x.com", "pw-Aa1!xyz")
        self.other = User.objects.create_user("n@x.com", "pw-Aa1!xyz")
        self.p = Product.objects.create(owner=self.u, name="Camera")
        self.c = Client()
        self.c.login(username="m@x.com", password="pw-Aa1!xyz")

    def test_register_and_profile(self):
        c = Client()
        c.get("/api/session/")
        tok = c.cookies["csrftoken"].value
        r = c.post("/api/register/", {"email": "new@x.com", "display_name": "New",
                                      "password1": "Str0ng!Passw0rd", "password2": "Str0ng!Passw0rd"},
                   content_type="application/json", HTTP_X_CSRFTOKEN=tok)
        self.assertEqual(r.status_code, 201, r.content)
        r = c.post("/api/profile/", {"display_name": "Renamed", "preferred_currency": "EUR"},
                   content_type="application/json", HTTP_X_CSRFTOKEN=tok)
        self.assertEqual(r.json()["display_name"], "Renamed")
        self.assertEqual(r.json()["preferred_currency"], "EUR")

    def test_purchase_create_and_scope(self):
        r = self.c.post("/api/purchases/", {"retailer_name": "Shop", "invoice_number": "INV-1",
                                            "total": "100.00", "items": [{"description": "Cam", "quantity": 1,
                                            "unit_price": "100.00", "product_id": self.p.pk}]},
                        content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        other = Client(); other.login(username="n@x.com", password="pw-Aa1!xyz")
        self.assertEqual(other.get(f"/api/purchases/{r.json()['id']}/").status_code, 404)
        bad = self.c.post("/api/purchases/", {"items": [{"description": "X", "product_id": 99999}]},
                          content_type="application/json")
        self.assertEqual(bad.status_code, 400)

    def test_service_create_and_ownership_event(self):
        r = self.c.post("/api/service/", {"product_id": self.p.pk, "service_type": "REPAIR",
                                          "service_date": "2026-12-01", "provider": "FixIt",
                                          "work_performed": "Cleaned"}, content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        r = self.c.post("/api/ownership/", {"product_id": self.p.pk, "event_type": "GIFT",
                                            "event_date": "2026-12-01", "previous_owner_description": "Aunt",
                                            "new_owner_description": "Me"}, content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(self.c.get("/api/ownership/").json()["events"][0]["previous"], "Aunt")

    def test_sharing_link_lifecycle_and_public_scope(self):
        r = self.c.post("/api/sharing/links/", {"product_id": self.p.pk, "sections": ["identity"]},
                        content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        url = r.json()["url"]
        token = url.rstrip("/").split("/")[-1]
        pub = Client()
        data = pub.get(f"/api/public/passports/{token}/").json()
        self.assertEqual(data["product"]["name"], "Camera")
        self.assertNotIn("warranties", data)
        self.assertEqual(pub.post(f"/api/sharing/links/{r.json()['id']}/revoke/", {}, content_type="application/json").status_code, 401)
        self.assertEqual(self.c.post(f"/api/sharing/links/{r.json()['id']}/revoke/", {}, content_type="application/json").status_code, 200)
        self.assertEqual(Client().get(f"/api/public/passports/{token}/").status_code, 404)

    def test_gmail_status_and_staff_only_app_config(self):
        staff = User.objects.create_superuser("admin@x.com", "pw-Aa1!xyz")
        r = self.c.get("/api/gmail/status/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("redirect_uri", r.json())
        self.assertEqual(self.c.post("/api/gmail/app-config/", {"client_id": "x"}, content_type="application/json").status_code, 403)
        admin = Client(); admin.login(username="admin@x.com", password="pw-Aa1!xyz")
        r = admin.post("/api/gmail/app-config/", {"client_id": "cid", "client_secret": "sec"}, content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(admin.get("/api/gmail/status/").json()["configured"])

    def test_claim_kit_pdf_packet(self):
        import io
        from datetime import timedelta
        from decimal import Decimal

        from django.utils import timezone
        from pypdf import PdfReader

        from purchases.models import Purchase, PurchaseItem
        from servicing.models import ServiceRecord
        from warranties.models import Warranty

        purchase = Purchase.objects.create(owner=self.u, retailer_name="TechWorld", invoice_number="INV-9",
                                           purchase_date=timezone.localdate() - timedelta(days=30),
                                           total="899.00", currency="USD")
        PurchaseItem.objects.create(purchase=purchase, product=self.p, description="Camera",
                                    quantity=1, unit_price=Decimal("899.00"))
        Warranty.objects.create(product=self.p, provider="Canon Care", coverage_type="MANUFACTURER",
                                reference_number="W-1", claim_contact="claims@canon.example",
                                start_date=timezone.localdate() - timedelta(days=30),
                                end_date=timezone.localdate() + timedelta(days=335))
        ServiceRecord.objects.create(product=self.p, service_date=timezone.localdate() - timedelta(days=3),
                                     service_type="REPAIR", provider="FixIt", work_performed="Replaced sensor")

        response = self.c.get(
            f"/api/products/{self.p.pk}/claim-kit.pdf?issue=Screen%20flickers")
        self.assertEqual(response.status_code, 200)
        body = b"".join(response.streaming_content)
        self.assertTrue(body.startswith(b"%PDF"))
        text = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(body)).pages)
        self.assertIn("Canon Care", text)
        self.assertIn("Screen flickers", text)
        self.assertIn("INV-9", text)
        self.assertIn("Replaced sensor", text)

        other = Client(); other.login(username="n@x.com", password="pw-Aa1!xyz")
        self.assertEqual(other.get(f"/api/products/{self.p.pk}/claim-kit.pdf").status_code, 404)

    def test_insurance_snapshot_pdf_and_csv(self):
        import io
        from decimal import Decimal

        from pypdf import PdfReader

        from products.models import ProductIdentifier
        from purchases.models import Purchase, PurchaseItem

        ProductIdentifier.objects.create(product=self.p, identifier_type="SERIAL", identifier_value="CAM-123")
        purchase = Purchase.objects.create(owner=self.u, retailer_name="TechWorld", invoice_number="INV-5",
                                           total=Decimal("899.00"), currency="USD")
        PurchaseItem.objects.create(purchase=purchase, product=self.p, description="Camera",
                                    quantity=1, unit_price=Decimal("899.00"))
        other = Product.objects.create(owner=self.other, name="SecretOther")

        pdf = self.c.get("/api/insurance-snapshot.pdf")
        self.assertEqual(pdf.status_code, 200)
        body = b"".join(pdf.streaming_content)
        self.assertTrue(body.startswith(b"%PDF"))
        text = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(body)).pages)
        self.assertIn("Camera", text)
        self.assertIn("CAM-123", text)
        self.assertIn("899", text)
        self.assertNotIn("SecretOther", text)

        csv_response = self.c.get("/api/insurance-snapshot.csv")
        self.assertEqual(csv_response.status_code, 200)
        csv_text = csv_response.content.decode()
        self.assertIn("CAM-123", csv_text)
        self.assertIn("899.00", csv_text)
        self.assertNotIn("SecretOther", csv_text)

    def test_demo_seed_only_into_empty_registry(self):
        from evidence.models import EvidenceItem

        fresh = User.objects.create_user("fresh@x.com", "pw-Aa1!xyz")
        c = Client(); c.login(username="fresh@x.com", password="pw-Aa1!xyz")
        r = c.post("/api/demo-seed/", {}, content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(fresh.products.count(), 1)  # the demo camera
        self.assertTrue(EvidenceItem.objects.filter(owner=fresh, processing_status="NEEDS_REVIEW").exists())
        # second load refused — real registries are never polluted
        r2 = c.post("/api/demo-seed/", {}, content_type="application/json")
        self.assertEqual(r2.status_code, 400)

    def test_demo_seed_requires_auth(self):
        self.assertEqual(Client().post("/api/demo-seed/", {}, content_type="application/json").status_code, 401)

    def test_labels_pdf_sheet(self):
        import io

        from pypdf import PdfReader

        r = self.c.get(f"/api/labels.pdf?ids={self.p.pk}")
        self.assertEqual(r.status_code, 200, r.content if hasattr(r, "content") else "")
        body = b"".join(r.streaming_content)
        self.assertTrue(body.startswith(b"%PDF"))
        text = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(body)).pages)
        self.assertIn("Camera", text)
        # another user's product id yields no labels -> 400, never their label
        bad = self.c.get("/api/labels.pdf?ids=99999")
        self.assertEqual(bad.status_code, 400)

    def test_share_target_text_and_file(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from evidence.models import EvidenceItem

        # anonymous share: bounced to the app root, nothing created
        anon = Client()
        r = anon.post("/api/evidence/share/", {"text": "hello receipt"}, follow=False)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(EvidenceItem.objects.count(), 0)

        # logged-in text share: lands in inbox processed (Needs Review)
        r = self.c.post("/api/evidence/share/", {"title": "Shared invoice", "text": "Shop\nInvoice: INV-SHARE-1\nTotal 12.00"})
        self.assertEqual(r.status_code, 302, r.content if hasattr(r, "content") else "")
        item = EvidenceItem.objects.get(owner=self.u, title="Shared invoice")
        self.assertEqual(item.processing_status, "NEEDS_REVIEW")
        self.assertIn(f"/evidence/{item.pk}", r.url)

        # logged-in file share: received, awaiting OCR trigger
        r = self.c.post("/api/evidence/share/", {
            "title": "Shared photo", "files": SimpleUploadedFile("r.txt", b"Invoice total 9.00", content_type="text/plain")})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(EvidenceItem.objects.filter(owner=self.u, title="Shared photo", processing_status="RECEIVED").exists())

    def test_shelfie_candidates_and_bulk_create(self):
        import io
        from unittest import mock

        import cv2
        import numpy as np
        from django.core.files.uploadedfile import SimpleUploadedFile

        from evidence.shelfie import scan_image_bytes
        from ocr_engine.extraction import extract_identifiers

        found = extract_identifiers("Camera SN: ABC123456\nIMEI 359868107542310\nEAN 4549292197905\nPrice 499.00")
        kinds = {(c["type"], c["value"]) for c in found}
        self.assertIn(("SERIAL", "ABC123456"), kinds)
        self.assertIn(("IMEI", "359868107542310"), kinds)
        self.assertIn(("BARCODE", "4549292197905"), kinds)

        class StubEngine:
            name = "stub"
            version = "1"

            def run(self, image):
                return "Device SN: ZZZ998877\nBarcode 5901234123457"

        img = np.full((100, 200, 3), 255, dtype=np.uint8)
        ok, png = cv2.imencode(".png", img)
        self.assertTrue(ok)
        cands = scan_image_bytes(png.tobytes(), engine=StubEngine())
        self.assertTrue(any(c["value"] == "ZZZ998877" for c in cands))

        # API: bulk-create skips identifiers already registered
        from products.models import ProductIdentifier

        ProductIdentifier.objects.create(product=self.p, identifier_type="SERIAL", identifier_value="TAKEN-1")
        r = self.c.post("/api/products/bulk/", {"items": [
            {"name": "Shelf item A", "identifier_type": "SERIAL", "identifier_value": "TAKEN-1"},
            {"name": "Shelf item B", "identifier_type": "BARCODE", "identifier_value": "5901234123457"},
        ]}, content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(len(r.json()["created"]), 1)
        self.assertEqual(r.json()["skipped"], 1)

        # shelfie endpoint with stubbed engine (no real OCR in tests)
        with mock.patch("ocr_engine.engines.get_engine", return_value=StubEngine()):
            up = SimpleUploadedFile("shelf.png", png.tobytes(), content_type="image/png")
            r = self.c.post("/api/shelfie/", {"files": up})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(any(c["value"] == "ZZZ998877" for c in r.json()["candidates"]))

    def test_api_tokens_bearer_auth_lifecycle(self):
        import json

        from accounts.models import ApiToken

        # create via session (raw shown once, only hash stored)
        r = self.c.post("/api/tokens/", json.dumps({"name": "ext"}), content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        raw = r.json()["token"]
        token_id = r.json()["id"]
        stored = ApiToken.objects.get(pk=token_id)
        self.assertNotEqual(stored.token_hash, raw)
        listing = self.c.get("/api/tokens/").content.decode()
        self.assertNotIn(raw, listing)  # raw token never listed again

        # bearer auth creates evidence as that user, no CSRF token needed
        ext = Client()
        r = ext.post("/api/evidence/", {"raw_text": "Token receipt total 7"},
                     HTTP_AUTHORIZATION=f"Bearer {raw}")
        self.assertEqual(r.status_code, 201, r.content)
        from evidence.models import EvidenceItem

        self.assertTrue(EvidenceItem.objects.filter(owner=self.u, title__icontains="receipt").exists() or
                        EvidenceItem.objects.filter(owner=self.u).exists())

        # invalid token rejected everywhere
        bad = Client().post("/api/evidence/", {"raw_text": "x"}, HTTP_AUTHORIZATION="Bearer nope")
        self.assertEqual(bad.status_code, 401)

        # another user cannot revoke it
        other = Client(); other.login(username="n@x.com", password="pw-Aa1!xyz")
        self.assertEqual(other.post(f"/api/tokens/{token_id}/revoke/", {}, content_type="application/json").status_code, 404)

        # revoke -> token dead immediately
        self.assertEqual(self.c.post(f"/api/tokens/{token_id}/revoke/", {}, content_type="application/json").status_code, 200)
        dead = Client().post("/api/evidence/", {"raw_text": "x"}, HTTP_AUTHORIZATION=f"Bearer {raw}")
        self.assertEqual(dead.status_code, 401)

    def test_review_suggests_purchase_by_invoice_number(self):
        from purchases.models import Purchase

        Purchase.objects.create(owner=self.u, retailer_name="TechWorld", invoice_number="INV-SUGGEST-1")
        created = self.c.post("/api/evidence/", {
            "title": "t", "evidence_type": "PURCHASE_INVOICE",
            "raw_text": "TechWorld\nInvoice No: INV-SUGGEST-1\nTotal 10.00"})
        self.assertEqual(created.status_code, 201, created.content)
        detail = self.c.get(f"/api/evidence/{created.json()['id']}/").json()
        self.assertIsNotNone(detail["suggested_purchase"])
        self.assertEqual(detail["suggested_purchase"]["matched_by"], "invoice_number")

    def test_process_all_drains_received_queue(self):
        from django.test import override_settings

        from evidence.models import EvidenceItem
        from evidence.services import create_evidence

        create_evidence(self.u, title="q1", raw_text="Invoice A total 5")
        create_evidence(self.u, title="q2", raw_text="Invoice B total 6")
        create_evidence(self.other, title="not mine", raw_text="Invoice C total 7")
        r = self.c.post("/api/evidence/process-all/", {}, content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["processed"], 2)
        self.assertEqual(EvidenceItem.objects.filter(owner=self.u, processing_status="NEEDS_REVIEW").count(), 2)
        # other user's item untouched
        self.assertTrue(EvidenceItem.objects.filter(owner=self.other, processing_status="RECEIVED").exists())

        # async mode: counts as queued, worker would drain later
        create_evidence(self.u, title="q3", raw_text="Invoice D total 8")
        with override_settings(SEALIT_OCR_ASYNC=True):
            r = self.c.post("/api/evidence/process-all/", {}, content_type="application/json")
        self.assertEqual(r.json()["queued"], 1)

    def test_wallet_card_pdf(self):
        import io

        from pypdf import PdfReader

        from products.models import ProductIdentifier

        ProductIdentifier.objects.create(product=self.p, identifier_type="SERIAL", identifier_value="WALLET-9")
        r = self.c.get(f"/api/products/{self.p.pk}/wallet-card.pdf")
        self.assertEqual(r.status_code, 200)
        body = b"".join(r.streaming_content)
        self.assertTrue(body.startswith(b"%PDF"))
        text = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(body)).pages)
        self.assertIn("Camera", text)
        self.assertIn("WALLET-9", text)
        other = Client(); other.login(username="n@x.com", password="pw-Aa1!xyz")
        self.assertEqual(other.get(f"/api/products/{self.p.pk}/wallet-card.pdf").status_code, 404)

    def test_notifications_and_passport_pdf(self):
        r = self.c.post("/api/notifications/", {"title": "Ring bell", "due_date": "2026-12-20"},
                        content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        data = self.c.get(f"/api/products/{self.p.pk}/passport/").json()
        self.assertEqual(data["product"]["name"], "Camera")
        pdf = self.c.get(f"/api/products/{self.p.pk}/passport.pdf?sections=identity&warranty")
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(b"".join(pdf.streaming_content).startswith(b"%PDF"))
