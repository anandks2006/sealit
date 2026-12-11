"""Sign in with Google (OIDC) tests — Google's token exchange is mocked at
the service boundary; routing, state handling, account linking and session
login are exercised for real."""
from unittest import mock
from urllib.parse import parse_qs, urlparse

from django.test import TestCase, override_settings
from django.urls import reverse

from integrations.models import GoogleAppConfig

from .models import User


def configure_app():
    config = GoogleAppConfig.get_solo()
    config.client_id = "login-client.apps.googleusercontent.com"
    config.set_client_secret("login-secret")
    config.save()
    return config


CLAIMS = {
    "sub": "google-123",
    "email": "grace@example.com",
    "email_verified": True,
    "name": "Grace Hopper",
}


class GoogleLoginButtonTests(TestCase):
    def test_login_page_shows_sign_in_with_google(self):
        configure_app()
        response = self.client.get(reverse("accounts:login"))
        self.assertContains(response, "Sign in with Google")
        self.assertContains(response, reverse("accounts:google_login"))

    def test_register_page_shows_continue_with_google(self):
        response = self.client.get(reverse("accounts:register"))
        self.assertContains(response, "Continue with Google")


@override_settings(GOOGLE_CLIENT_ID="", GOOGLE_CLIENT_SECRET="")
class GoogleLoginFlowTests(TestCase):
    def setUp(self):
        configure_app()  # DB-backed app credentials (env empty on purpose)

    def test_login_redirects_to_google_chooser_with_openid_scope(self):
        response = self.client.get(reverse("accounts:google_login"))
        self.assertEqual(response.status_code, 302)
        query = parse_qs(urlparse(response.url).query)
        self.assertIn("accounts.google.com", response.url)
        self.assertIn("openid", query["scope"][0])
        self.assertIn("select_account", query["prompt"][0])
        self.assertEqual(self.client.session.get("google_login_state"), query["state"][0])

    def _callback(self, claims):
        session = self.client.session
        session["google_login_state"] = "good-state"
        session["google_login_redirect_uri"] = "http://testserver/accounts/google/callback/"
        session.save()
        # Views import exchange_login_code inside the function, so patch the
        # defining module.
        with mock.patch("integrations.gmail_service.exchange_login_code", return_value=claims):
            return self.client.get(
                reverse("accounts:google_callback") + "?code=abc&state=good-state",
                fetch_redirect_response=False,
            )

    def test_callback_creates_account_and_logs_in(self):
        response = self._callback(dict(CLAIMS))
        self.assertRedirects(response, reverse("dashboard:home"), fetch_redirect_response=False)
        user = User.objects.get(email="grace@example.com")
        self.assertEqual(user.display_name, "Grace Hopper")
        self.assertFalse(user.has_usable_password())
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)

    def test_callback_links_existing_account_by_email(self):
        existing = User.objects.create_user(email="grace@example.com", password="Str0ng!Passw0rd", display_name="Grace")
        response = self._callback(dict(CLAIMS))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(User.objects.filter(email="grace@example.com").count(), 1)
        self.assertEqual(int(self.client.session["_auth_user_id"]), existing.pk)

    def test_unverified_email_refused(self):
        claims = dict(CLAIMS, email_verified=False, email="mallory@example.com")
        response = self._callback(claims)
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertFalse(User.objects.filter(email="mallory@example.com").exists())
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_state_mismatch_refused(self):
        session = self.client.session
        session["google_login_state"] = "good-state"
        session["google_login_redirect_uri"] = "http://testserver/accounts/google/callback/"
        session.save()
        response = self.client.get(
            reverse("accounts:google_callback") + "?code=abc&state=evil-state",
            fetch_redirect_response=False,
        )
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)


@override_settings(GOOGLE_CLIENT_ID="", GOOGLE_CLIENT_SECRET="")
class GoogleLoginUnconfiguredTests(TestCase):
    def test_unconfigured_redirects_back_to_login_with_error(self):
        # fresh DB: no GoogleAppConfig row content, env empty
        response = self.client.get(reverse("accounts:google_login"), fetch_redirect_response=False)
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
