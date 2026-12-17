from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from products.models import Product
from purchases.models import Purchase

from .models import EvidenceAssociation, EvidenceItem
from .services import create_evidence, validate_upload

RECEIPT = """TechWorld
Invoice No: INV-9
Date: 2026-12-01
Grand Total: 250.00 USD
USB Drive x1  250.00
"""


class EvidenceServiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="ada@example.com", password="x" * 12)
        self.other = User.objects.create_user(email="bob@example.com", password="x" * 12)

    def test_pasted_text_evidence_received(self):
        item = create_evidence(self.user, title="SMS", raw_text=RECEIPT, source_type="SMS_PASTE")
        self.assertEqual(item.processing_status, "RECEIVED")
        self.assertEqual(item.source_type, "SMS_PASTE")

    def test_duplicate_file_detected_by_checksum(self):
        upload = lambda: SimpleUploadedFile("r.txt", RECEIPT.encode(), content_type="text/plain")  # noqa: E731
        first = create_evidence(self.user, title="one", uploads=[upload()])
        second = create_evidence(self.user, title="two", uploads=[upload()])
        self.assertEqual(first.processing_status, "RECEIVED")
        self.assertEqual(second.processing_status, "DUPLICATE")
        self.assertEqual(second.duplicate_of, first)

    def test_duplicate_pasted_text_detected_via_indexed_hash(self):
        first = create_evidence(self.user, title="a", raw_text=RECEIPT)
        second = create_evidence(self.user, title="b", raw_text=RECEIPT)
        other = create_evidence(self.other, title="c", raw_text=RECEIPT)
        self.assertEqual(first.text_hash, second.text_hash)
        self.assertEqual(second.processing_status, "DUPLICATE")
        self.assertEqual(second.duplicate_of, first)
        self.assertEqual(other.processing_status, "RECEIVED")

    def test_two_workers_cannot_both_claim_the_same_item(self):
        """Regression: transition() was read-check-write, so two stale copies could both win RECEIVED->PROCESSING."""
        item = create_evidence(self.user, raw_text=RECEIPT)
        worker_a, worker_b = EvidenceItem.objects.get(pk=item.pk), EvidenceItem.objects.get(pk=item.pk)
        worker_a.transition("PROCESSING")
        with self.assertRaises(ValidationError):
            worker_b.transition("PROCESSING")

    def test_duplicate_is_per_user_not_global(self):
        upload = lambda: SimpleUploadedFile("r.txt", RECEIPT.encode(), content_type="text/plain")  # noqa: E731
        create_evidence(self.user, uploads=[upload()])
        other_item = create_evidence(self.other, uploads=[upload()])
        self.assertEqual(other_item.processing_status, "RECEIVED")

    def test_spoofed_extension_rejected(self):
        fake = SimpleUploadedFile("evil.pdf", RECEIPT.encode(), content_type="application/pdf")
        with self.assertRaises(ValidationError):
            validate_upload(fake)

    def test_state_machine_blocks_accept_from_received(self):
        item = create_evidence(self.user, title="x", raw_text="hello world text")
        with self.assertRaises(ValidationError):
            item.transition("ACCEPTED")

    def test_cross_user_association_rejected(self):
        item = create_evidence(self.user, title="x", raw_text=RECEIPT)
        others_product = Product.objects.create(owner=self.other, name="Theirs")
        assoc = EvidenceAssociation(evidence_item=item, product=others_product)
        with self.assertRaises(ValidationError):
            assoc.full_clean()

    def test_removing_association_keeps_evidence(self):
        item = create_evidence(self.user, title="Invoice", raw_text=RECEIPT)
        purchase = Purchase.objects.create(owner=self.user, retailer_name="Shop")
        assoc = EvidenceAssociation.objects.create(evidence_item=item, purchase=purchase)
        assoc.delete()  # unlinking never destroys the evidence itself
        self.assertTrue(EvidenceItem.objects.filter(pk=item.pk).exists())
        self.assertFalse(EvidenceAssociation.objects.filter(pk=assoc.pk).exists())


class EvidenceApiFlowTests(TestCase):
    """Evidence flows via the JSON API (React is the only frontend)."""

    def setUp(self):
        import json as _json  # noqa: F401  (kept for parity with helpers below)

        self.user = User.objects.create_user(email="ada@example.com", password="x" * 12)
        self.other = User.objects.create_user(email="bob@example.com", password="x" * 12)
        self.client.force_login(self.user)

    def _create_text(self, title="SMS invoice"):
        # The evidence API accepts multipart/form posts (like the React form).
        response = self.client.post("/api/evidence/", {
            "title": title, "evidence_type": "PURCHASE_INVOICE", "raw_text": RECEIPT,
        })
        self.assertEqual(response.status_code, 201, response.content)
        return EvidenceItem.objects.get(pk=response.json()["id"])

    def test_review_accept_creates_purchase_and_product(self):
        item = self._create_text()
        self.assertEqual(item.processing_status, "NEEDS_REVIEW")

        import json

        response = self.client.post(f"/api/evidence/{item.pk}/review/", json.dumps({
            "evidence_type": "PURCHASE_INVOICE", "retailer": "TechWorld", "invoice_number": "INV-9",
            "purchase_date": "2026-12-01", "currency": "USD", "total": "250.00",
            "create_purchase": True, "new_product_name": "USB Drive",
        }), content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        item.refresh_from_db()
        self.assertEqual(item.processing_status, "ACCEPTED")
        self.assertTrue(Product.objects.filter(owner=self.user, name="USB Drive").exists())
        self.assertTrue(Purchase.objects.filter(owner=self.user, invoice_number="INV-9").exists())

    def test_reject_keeps_original(self):
        import json

        item = self._create_text(title="junk")
        response = self.client.post(f"/api/evidence/{item.pk}/review/",
                                    json.dumps({"action": "reject"}), content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        item.refresh_from_db()
        self.assertEqual(item.processing_status, "REJECTED")
        self.assertTrue(EvidenceItem.objects.filter(pk=item.pk).exists())

    def test_cross_user_detail_and_download_404(self):
        item = create_evidence(self.other, title="Secret", uploads=[
            SimpleUploadedFile("s.txt", b"secret text", content_type="text/plain")
        ])
        attachment = item.attachments.first()
        self.assertEqual(self.client.get(f"/api/evidence/{item.pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/evidence/{item.pk}/files/{attachment.pk}/").status_code, 404)

    def test_upload_form_uses_normal_picker(self):
        # The regular file picker accepts uploads without forcing the camera
        # (the dedicated Scan page's camera button is a separate control).
        response = self.client.post("/api/evidence/", {
            "title": "Picker upload", "evidence_type": "OTHER",
            "files": SimpleUploadedFile("r.txt", b"picker receipt total 5", content_type="text/plain"),
        })
        self.assertEqual(response.status_code, 201, response.content)

    def test_search_matches_extracted_ocr_text(self):
        self._create_text(title="Shop SMS")
        response = self.client.get("/api/evidence/", {"q": "INV-9"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("Shop SMS", [r["title"] for r in response.json()["results"]])


class MalwareScannerTests(TestCase):
    def setUp(self):
        import sys
        import tempfile
        from pathlib import Path

        self.user = User.objects.create_user(email="ada@example.com", password="x" * 12)
        self.tmpdir = Path(tempfile.mkdtemp(prefix="sealit-scan-"))
        self.script = self.tmpdir / "fake_scanner.py"
        self.script.write_text(
            "import sys\n"
            "data = open(sys.argv[-1], 'rb').read()\n"
            "print('EICAR found' if b'EICAR-TEST' in data else 'clean')\n"
            "sys.exit(1 if b'EICAR-TEST' in data else 0)\n",
            encoding="utf-8",
        )
        self.cmd = f"{sys.executable} {self.script}"

    def test_clean_upload_scanned_and_accepted(self):
        from django.test import override_settings

        with override_settings(SEALIT_MALWARE_SCANNER_CMD=self.cmd):
            item = create_evidence(self.user, title="Clean", uploads=[
                SimpleUploadedFile("ok.txt", b"harmless receipt text", content_type="text/plain")
            ])
        self.assertEqual(item.attachments.first().scan_status, "CLEAN")
        self.assertIsNotNone(item.attachments.first().scanned_at)

    def test_infected_upload_rejected(self):
        from django.test import override_settings

        with override_settings(SEALIT_MALWARE_SCANNER_CMD=self.cmd):
            with self.assertRaises(ValidationError):
                create_evidence(self.user, title="Bad", uploads=[
                    SimpleUploadedFile("evil.txt", b"EICAR-TEST payload", content_type="text/plain")
                ])
        self.assertEqual(EvidenceItem.objects.filter(owner=self.user).count(), 0)

    def test_unconfigured_scanner_records_skipped(self):
        from django.test import override_settings

        with override_settings(SEALIT_MALWARE_SCANNER_CMD=""):
            item = create_evidence(self.user, title="No scanner", uploads=[
                SimpleUploadedFile("ok.txt", b"some text content here", content_type="text/plain")
            ])
        self.assertEqual(item.attachments.first().scan_status, "SKIPPED")


class CameraPageTests(TestCase):
    def test_react_scanner_has_dedicated_camera_button(self):
        # The React Scan page has a separate camera-capture input (native
        # camera on mobile) distinct from the regular file picker.
        import os

        from django.conf import settings

        source = open(os.path.join(settings.BASE_DIR, "web", "src", "pages", "Evidence.jsx"),
                      encoding="utf-8").read()
        self.assertIn('capture="environment"', source)


class EvidenceQueueWorkerTests(TestCase):
    def test_worker_drains_received_items_once(self):
        import io

        from django.core.management import call_command

        user = User.objects.create_user(email="ada@example.com", password="x" * 12)
        item = create_evidence(user, title="Queued SMS", raw_text=RECEIPT, source_type="SMS_PASTE")
        self.assertEqual(item.processing_status, "RECEIVED")  # service-level intake does not auto-process files/text here

        out = io.StringIO()
        call_command("process_evidence_queue", stdout=out)
        item.refresh_from_db()
        self.assertEqual(item.processing_status, "NEEDS_REVIEW")
        self.assertIn("Processed 1 item(s)", out.getvalue())

        out2 = io.StringIO()
        call_command("process_evidence_queue", stdout=out2)
        self.assertIn("Processed 0 item(s)", out2.getvalue())

    def test_stale_processing_items_reclaimed(self):
        import io
        from datetime import timedelta

        from django.core.management import call_command
        from django.utils import timezone

        user = User.objects.create_user(email="ada@example.com", password="x" * 12)
        item = create_evidence(user, title="Stuck", raw_text=RECEIPT, source_type="SMS_PASTE")
        # Simulate a worker that died mid-job an hour ago.
        EvidenceItem.objects.filter(pk=item.pk).update(
            processing_status="PROCESSING", updated_at=timezone.now() - timedelta(hours=1)
        )
        out = io.StringIO()
        call_command("process_evidence_queue", stdout=out)
        item.refresh_from_db()
        self.assertIn("Reclaimed 1 stale", out.getvalue())
        self.assertEqual(item.processing_status, "NEEDS_REVIEW")


class AsyncOcrModeTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="ada@example.com", password="x" * 12)
        self.client.force_login(self.user)

    def test_upload_is_queued_not_processed_inline_then_worker_drains_it(self):
        import json

        from django.core.management import call_command
        from django.test import override_settings

        with override_settings(SEALIT_OCR_ASYNC=True):
            response = self.client.post("/api/evidence/", {
                "title": "r", "evidence_type": "OTHER",
                "files": SimpleUploadedFile("r.txt", RECEIPT.encode(), content_type="text/plain"),
            })
            self.assertEqual(response.status_code, 201, response.content)
            item = EvidenceItem.objects.get()
            self.assertEqual(item.processing_status, "RECEIVED")  # not blocked on OCR in the request

            call_command("process_evidence_queue", "--once")
            item.refresh_from_db()
            self.assertEqual(item.processing_status, "NEEDS_REVIEW")

            # retry in async mode re-queues instead of running inline
            response = self.client.post(f"/api/evidence/{item.pk}/process/", json.dumps({}),
                                        content_type="application/json")
            self.assertEqual(response.status_code, 200, response.content)
            self.assertTrue(response.json()["queued"])
            item.refresh_from_db()
            self.assertEqual(item.processing_status, "RECEIVED")


class OneConfirmCaptureTests(TestCase):
    def test_receipt_becomes_purchase_product_and_warranty_in_one_review(self):
        from datetime import date

        from warranties.models import Warranty

        from .services import add_months

        self.assertEqual(add_months(date(2026, 1, 31), 1), date(2026, 2, 28))
        self.assertEqual(add_months(date(2026, 12, 15), 24), date(2028, 12, 15))

        import json

        user = User.objects.create_user(email="cap@example.com", password="x" * 12)
        self.client.force_login(user)
        text = RECEIPT + "Includes 2 year warranty\n"
        created = self.client.post("/api/evidence/", {
            "title": "t", "evidence_type": "PURCHASE_INVOICE", "raw_text": text})
        self.assertEqual(created.status_code, 201, created.content)
        item = EvidenceItem.objects.get()
        # The React review defaults come from extracted data (line items ->
        # first product name); the API accepts the same one-confirm payload.
        response = self.client.post(f"/api/evidence/{item.pk}/review/", json.dumps({
            "evidence_type": "PURCHASE_INVOICE", "retailer": "TechWorld",
            "purchase_date": "2026-12-01", "currency": "USD", "total": "250.00",
            "warranty_months": 24, "create_purchase": True, "new_product_name": "USB Drive"}),
            content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        warranty = Warranty.objects.get(product__owner=user)
        self.assertEqual((warranty.start_date, warranty.end_date), (date(2026, 12, 1), date(2028, 12, 1)))
        self.assertEqual(warranty.computed_status(date(2027, 1, 1)), "ACTIVE")
        self.assertTrue(warranty.evidence_links.exists())
