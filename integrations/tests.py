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


class GmailAttachmentTests(TestCase):
    """Gmail serves attachments by id; a fake API checks they are really fetched."""

    def setUp(self):
        import base64

        self.b64 = lambda b: base64.urlsafe_b64encode(b).decode()
        self.pdf = b"%PDF-1.4 fake receipt"
        self.user = User.objects.create_user("g@x.com", "pw-Aa1!xyz")
        self.conn = GmailConnection.objects.create(user=self.user, email_address="g@x.com", status="CONNECTED")
        part = lambda name, **body: {"filename": name, "mimeType": "application/octet-stream", "body": body}
        self.raw = {"id": "m1", "snippet": "snip", "payload": {
            "headers": [{"name": "Subject", "value": "Your invoice"}, {"name": "From", "value": "shop@x.com"}],
            "mimeType": "multipart/mixed", "parts": [
                {"mimeType": "text/html", "body": {"data": self.b64(b"<p>Thanks</p>")}},
                part("invoice.pdf", attachmentId="A1", size=len(self.pdf)),
                part("malware.exe", attachmentId="A2", size=10),
                part("huge.pdf", attachmentId="A3", size=10**9),
            ]}}
        outer = self
        self.fetched = []

        class Exec:
            def __init__(s, value): s.value = value
            def execute(s): return s.value

        class Attachments:
            def get(s, userId, messageId, id):
                outer.fetched.append(id)
                return Exec({"data": outer.b64(outer.pdf)})

        class Messages:
            def list(s, **kw): outer.list_kw = kw; return Exec({"messages": [{"id": "m1"}]})
            def get(s, **kw): return Exec(outer.raw)
            def attachments(s): return Attachments()

        class Users:
            def messages(s): return Messages()

        class Svc:
            def users(s): return Users()

        from unittest import mock

        self.patches = [mock.patch("integrations.gmail_service._gmail_service", return_value=Svc()),
                        mock.patch("integrations.gmail_service._require_configured")]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def test_listing_downloads_nothing_and_uses_default_query(self):
        from integrations.gmail_service import DEFAULT_QUERY, list_messages

        msgs = list_messages({}, query="")
        self.assertEqual(self.fetched, [])
        self.assertEqual(self.list_kw["q"], DEFAULT_QUERY)
        self.assertEqual([a["filename"] for a in msgs[0]["attachments"]], ["invoice.pdf", "malware.exe", "huge.pdf"])

    def test_import_fetches_allowed_attachment_only_and_is_idempotent(self):
        from integrations.gmail_service import fetch_message

        message = fetch_message({}, "m1")
        self.assertEqual(self.fetched, ["A1"])  # exe and oversize never downloaded
        item, created = import_message(self.user, self.conn, message)
        self.assertTrue(created)
        self.assertEqual([a.file_name for a in item.attachments.all()], ["invoice.pdf"])
        self.assertEqual(item.attachments.get().original_file.read(), self.pdf)
        self.assertIn("Thanks", item.raw_text)  # HTML-only body is kept as text
        _, created_again = import_message(self.user, self.conn, fetch_message({}, "m1"))
        self.assertFalse(created_again)


class AutoImportTests(TestCase):
    def setUp(self):
        from unittest import mock

        from .crypto import encrypt_credentials
        from .models import GmailConnection

        self.mock = mock
        self.user = User.objects.create_user(email="auto@x.com", password="x" * 12)
        self.conn = GmailConnection.objects.create(
            user=self.user, email_address="auto@x.com", status=GmailConnection.Status.CONNECTED,
            encrypted_credentials=encrypt_credentials(
                {"token": "t", "refresh_token": "r", "token_uri": "https://oauth2.googleapis.com/token",
                 "client_id": "cid", "client_secret": "sec", "scopes": []}),
            auto_import_enabled=True, auto_import_query='invoice')
        self.message = {"id": "auto-1", "subject": "Your invoice", "from": "shop@x.com",
                        "snippet": "", "body_text": "Invoice INV-AUTO total 10", "attachments": []}

    def test_sweep_imports_once_then_dedupes(self):
        from .gmail_service import run_auto_import

        with self.mock.patch("integrations.gmail_service.list_messages", return_value=[self.message]) as mocked:
            first = run_auto_import(self.conn)
            self.assertEqual(first["imported"], 1)
            second = run_auto_import(self.conn)
            self.assertEqual(second["imported"], 0)
            self.assertEqual(second["skipped"], 1)
            self.assertTrue(mocked.called)

    def test_disabled_sweep_is_noop(self):
        from .gmail_service import run_auto_import

        self.conn.auto_import_enabled = False
        self.conn.save(update_fields=["auto_import_enabled"])
        with self.mock.patch("integrations.gmail_service.list_messages") as mocked:
            result = run_auto_import(self.conn)
        self.assertEqual(result["reason"], "disabled")
        mocked.assert_not_called()

    def test_api_config_save(self):
        import json

        self.assertEqual(self.client.login(email="auto@x.com", password="x" * 12), True)
        r = self.client.post("/api/gmail/auto-import/", json.dumps({"enabled": True, "query": "receipt2026"}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        self.conn.refresh_from_db()
        self.assertTrue(self.conn.auto_import_enabled)
        self.assertEqual(self.conn.auto_import_query, "receipt2026")
