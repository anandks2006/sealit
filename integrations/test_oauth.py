"""OAuth flow tests: real URL building/config checks, mocked code exchange.

No network and no real Google credentials are involved. The exchange with
Google is mocked at the service boundary (`exchange_code`); everything
around it (state handling, session, encrypted storage) is exercised for real.
"""
from urllib.parse import parse_qs, urlparse

from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User

from .crypto import decrypt_credentials
from .gmail_service import build_auth_url, refresh_payload
from .models import GmailConnection

GOOGLE_CFG = {
    "GOOGLE_CLIENT_ID": "test-client-id.apps.googleusercontent.com",
    "GOOGLE_CLIENT_SECRET": "test-secret",
}
CALLBACK = "http://testserver/integrations/gmail/callback/"


@override_settings(**GOOGLE_CFG)
class AuthUrlTests(TestCase):
    def test_build_auth_url_contains_client_redirect_and_state(self):
        url, state = build_auth_url(CALLBACK)
        self.assertIn("accounts.google.com", url)
        self.assertIn("client_id=test-client-id.apps.googleusercontent.com", url)
        self.assertIn("state=" + state, url)
        self.assertGreater(len(state), 10)
        # read-only scope only
        self.assertIn("gmail.readonly", url)


@override_settings(**GOOGLE_CFG)
class ConnectFlowTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="ada@example.com", password="x" * 12)
        self.client.force_login(self.user)

    def test_connect_redirects_to_google_and_stores_state(self):
        response = self.client.get(reverse("integrations:connect"))
        self.assertEqual(response.status_code, 302)
        location = response.url
        self.assertIn("accounts.google.com", location)
        state_in_url = parse_qs(urlparse(location).query)["state"][0]
        self.assertEqual(self.client.session.get("gmail_oauth_state"), state_in_url)

    def test_callback_state_mismatch_rejected(self):
        session = self.client.session
        session["gmail_oauth_state"] = "good-state"
        session["gmail_redirect_uri"] = CALLBACK
        session.save()
        response = self.client.get(reverse("integrations:callback") + "?code=abc&state=bad-state")
        self.assertRedirects(response, "/gmail", fetch_redirect_response=False)
        self.assertFalse(GmailConnection.objects.filter(user=self.user).exists())

    def test_callback_success_stores_encrypted_credentials(self):
        from unittest import mock

        payload = {
            "token": "access-token-123", "refresh_token": "refresh-456",
            "token_uri": "https://oauth2.googleapis.com/token",
            "client_id": GOOGLE_CFG["GOOGLE_CLIENT_ID"], "client_secret": "test-secret",
            "scopes": ["https://www.googleapis.com/auth/gmail.readonly"], "expiry": "",
        }
        session = self.client.session
        session["gmail_oauth_state"] = "good-state"
        session["gmail_redirect_uri"] = CALLBACK
        session.save()
        with mock.patch("integrations.views.exchange_code", return_value=(payload, "ada@gmail.com")) as mocked:
            response = self.client.get(reverse("integrations:callback") + "?code=abc&state=good-state")
        mocked.assert_called_once()
        self.assertRedirects(response, "/gmail", fetch_redirect_response=False)
        connection = GmailConnection.objects.get(user=self.user)
        self.assertEqual(connection.status, GmailConnection.Status.CONNECTED)
        self.assertEqual(connection.email_address, "ada@gmail.com")
        # Stored encrypted: plaintext token must not appear, decryption round-trips.
        self.assertNotIn("access-token-123", connection.encrypted_credentials)
        self.assertEqual(decrypt_credentials(connection.encrypted_credentials)["token"], "access-token-123")


class RefreshPayloadTests(TestCase):
    class FakeCreds:
        def __init__(self, expired):
            self.expired = expired
            self.refresh_token = "refresh-1"
            self.token = "old-access"
            self.expiry = None
            self.refresh_called = False

        def refresh(self, request):
            self.refresh_called = True
            self.token = "new-access"

    def _run(self, expired):
        from unittest import mock

        fake = self.FakeCreds(expired)
        payload = {"token": "old-access", "refresh_token": "refresh-1"}
        with mock.patch("integrations.gmail_service._credentials_from_payload", return_value=fake):
            updated, refreshed = refresh_payload(payload)
        return fake, updated, refreshed

    def test_expired_token_is_refreshed(self):
        fake, updated, refreshed = self._run(expired=True)
        self.assertTrue(refreshed)
        self.assertTrue(fake.refresh_called)
        self.assertEqual(updated["token"], "new-access")

    def test_valid_token_left_alone(self):
        fake, updated, refreshed = self._run(expired=False)
        self.assertFalse(refreshed)
        self.assertFalse(fake.refresh_called)
        self.assertEqual(updated["token"], "old-access")


class AppConfigStorageTests(TestCase):
    """App OAuth client lives encrypted in the DB (staff-managed), with
    env vars only as fallback — never plaintext in files/settings."""

    def test_db_config_used_when_env_empty(self):
        from .gmail_service import app_credentials, is_configured
        from .models import GoogleAppConfig

        config = GoogleAppConfig.get_solo()
        config.client_id = "db-client.apps.googleusercontent.com"
        config.set_client_secret("db-secret-value")
        config.save()
        with override_settings(GOOGLE_CLIENT_ID="", GOOGLE_CLIENT_SECRET=""):
            self.assertTrue(is_configured())
            client_id, secret = app_credentials()
            self.assertEqual(client_id, "db-client.apps.googleusercontent.com")
            self.assertEqual(secret, "db-secret-value")
        # auth URL built from DB credentials
        url, _state = build_auth_url(CALLBACK)
        self.assertIn("db-client.apps.googleusercontent.com", url)

    def test_secret_stored_encrypted_not_plaintext(self):
        from .models import GoogleAppConfig

        config = GoogleAppConfig.get_solo()
        config.set_client_secret("super-secret-value")
        config.save()
        config.refresh_from_db()
        self.assertNotIn("super-secret-value", config.encrypted_client_secret)
        self.assertEqual(config.get_client_secret(), "super-secret-value")

    def test_staff_can_save_via_api_nonstaff_cannot(self):
        import json

        from .models import GoogleAppConfig

        staff = User.objects.create_superuser(email="admin@example.com", password="x" * 12)
        plain = User.objects.create_user(email="plain@example.com", password="x" * 12)

        self.client.force_login(plain)
        response = self.client.post("/api/gmail/app-config/", json.dumps({
            "client_id": "plain-client", "client_secret": "plain-secret",
        }), content_type="application/json")
        self.assertEqual(response.status_code, 403)
        self.assertFalse(GoogleAppConfig.get_solo().client_id)

        self.client.force_login(staff)
        response = self.client.post("/api/gmail/app-config/", json.dumps({
            "client_id": "staff-client.apps.googleusercontent.com",
            "client_secret": "staff-secret-value",
        }), content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        config = GoogleAppConfig.get_solo()
        self.assertEqual(config.client_id, "staff-client.apps.googleusercontent.com")
        self.assertEqual(config.get_client_secret(), "staff-secret-value")
        self.assertNotIn("staff-secret-value", config.encrypted_client_secret)

    def test_blank_secret_keeps_existing(self):
        import json

        from .models import GoogleAppConfig

        staff = User.objects.create_superuser(email="admin@example.com", password="x" * 12)
        config = GoogleAppConfig.get_solo()
        config.client_id = "old-client"
        config.set_client_secret("keep-me-secret")
        config.save()
        self.client.force_login(staff)
        self.client.post("/api/gmail/app-config/", json.dumps({
            "client_id": "new-client", "client_secret": "",
        }), content_type="application/json")
        config.refresh_from_db()
        self.assertEqual(config.client_id, "new-client")
        self.assertEqual(config.get_client_secret(), "keep-me-secret")
