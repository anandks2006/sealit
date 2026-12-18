from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User
from evidence.models import EvidenceItem

from .crypto import decrypt_credentials, encrypt_credentials
from .gmail_service import import_message
from .models import GmailConnection


def fake_message(mid="msg-1"):
    return {
        "id": mid,
        "subject": "Your invoice from TechWorld",
        "from": "shop@example.com",
        "snippet": "Invoice attached",
        "body_text": "Invoice No: INV-55\nGrand Total: 99.00 USD",
        "attachments": [
            {"filename": "invoice.txt", "mime_type": "text/plain", "data": b"Invoice No: INV-55\n"},
            {"filename": "malware.exe", "mime_type": "application/octet-stream", "data": b"MZ"},
        ],
    }


class CryptoTests(TestCase):
    def test_roundtrip_and_no_plaintext(self):
        token = encrypt_credentials({"token": "secret-token", "refresh_token": "r"})
        self.assertNotIn("secret-token", token)
        self.assertEqual(decrypt_credentials(token)["token"], "secret-token")
        self.assertEqual(decrypt_credentials("garbage"), {})


class GmailImportTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="ada@example.com", password="x" * 12)
        self.connection = GmailConnection.objects.create(
            user=self.user, email_address="ada@gmail.com", status=GmailConnection.Status.CONNECTED
        )

    def test_import_creates_evidence_and_skips_disallowed_attachments(self):
        item, created = import_message(self.user, self.connection, fake_message())
        self.assertTrue(created)
        self.assertEqual(item.source_type, "GMAIL")
        self.assertEqual(item.source_reference, "msg-1")
        self.assertEqual(item.attachments.count(), 1)  # .exe skipped by allow-list
        self.assertEqual(item.attachments.first().file_name, "invoice.txt")

    def test_duplicate_gmail_message_not_imported_twice(self):
        first, created1 = import_message(self.user, self.connection, fake_message())
        second, created2 = import_message(self.user, self.connection, fake_message())
        self.assertTrue(created1)
        self.assertFalse(created2)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(EvidenceItem.objects.filter(owner=self.user).count(), 1)

    @override_settings(GOOGLE_CLIENT_ID="", GOOGLE_CLIENT_SECRET="")
    def test_status_api_unconfigured_and_core_works(self):
        import json

        self.client.force_login(self.user)
        response = self.client.get("/api/gmail/status/")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["configured"])
        self.assertIn("/integrations/gmail/callback/", response.json()["redirect_uri"])
        # Core app remains usable without Gmail:
        response = self.client.post("/api/products/", json.dumps({"name": "Lamp"}), content_type="application/json")
        self.assertEqual(response.status_code, 201)


class EmailTextTests(TestCase):
    def test_html_only_email_with_jsonld_is_extracted_without_ocr(self):
        from integrations.gmail_service import _email_text
        from ocr_engine.extraction import extract_fields

        html = ('<html><body><p>Thanks!</p><script type="application/ld+json">{"@type":"Order",'
                '"orderNumber":"A-1","orderDate":"2025-03-12","priceCurrency":"INR","price":"250.00",'
                '"seller":{"name":"Acme Store"}}</script></body></html>')
        text = _email_text({"body_html": html, "body_text": ""})
        data, _ = extract_fields(text)
        self.assertEqual((data["order_number"], data["total"], data["purchase_date"]), ("A-1", "250.00", "2025-03-12"))
