from django.test import Client, SimpleTestCase, TestCase, override_settings

from config.settings import _database_from_url


class DatabaseUrlTests(SimpleTestCase):
    def test_postgres_url_parsed(self):
        db = _database_from_url("postgresql://sealit:p%40ss@db.internal:5433/sealitdb")
        self.assertEqual(db["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(db["NAME"], "sealitdb")
        self.assertEqual(db["USER"], "sealit")
        self.assertEqual(db["PASSWORD"], "p@ss")
        self.assertEqual(db["HOST"], "db.internal")
        self.assertEqual(db["PORT"], "5433")

    def test_sqlite_url_parsed(self):
        db = _database_from_url("sqlite:///db.sqlite3")
        self.assertEqual(db["ENGINE"], "django.db.backends.sqlite3")
        self.assertEqual(db["NAME"], "db.sqlite3")

    def test_sqlite_absolute_url_keeps_leading_slash(self):
        """Regression: sqlite:////app/data/db.sqlite3 used to become the relative 'app/data/db.sqlite3'."""
        self.assertEqual(_database_from_url("sqlite:////app/data/db.sqlite3")["NAME"], "/app/data/db.sqlite3")

    def test_unknown_scheme_rejected(self):
        with self.assertRaises(ValueError):
            _database_from_url("oracle://example/db")


class HealthAndPwaTests(TestCase):
    def test_health_endpoint_ok(self):
        response = Client().get("/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")
        self.assertTrue(response.json()["database"])

    def test_service_worker_served_at_root(self):
        response = Client().get("/sw.js")
        self.assertEqual(response.status_code, 200)
        body = b"".join(response.streaming_content).decode("utf-8", errors="replace")
        self.assertIn("sealit-v3", body)

    @override_settings(
        SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"),
        CSRF_TRUSTED_ORIGINS=["https://*.ngrok-free.dev"],
        ALLOWED_HOSTS=["*"],
    )
    def test_login_succeeds_behind_tls_tunnel(self):
        """Regression: POST /api/login/ via ngrok failed CSRF origin checks
        (browser Origin https://… vs Django seeing http://)."""
        import json

        from accounts.models import User

        User.objects.create_user(email="tun@x.com", password="pw-Aa1!xyz")
        client = Client(enforce_csrf_checks=True, HTTP_HOST="grunt-dab-fleshy.ngrok-free.dev",
                        HTTP_X_FORWARDED_PROTO="https")
        client.get("/api/session/", HTTP_ORIGIN="https://grunt-dab-fleshy.ngrok-free.dev")
        token = client.cookies["csrftoken"].value
        response = client.post(
            "/api/login/", json.dumps({"email": "tun@x.com", "password": "pw-Aa1!xyz"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
            HTTP_ORIGIN="https://grunt-dab-fleshy.ngrok-free.dev",
            HTTP_X_FORWARDED_PROTO="https",
        )
        self.assertEqual(response.status_code, 200, response.content)

    def test_spa_shell_links_manifest(self):
        # The React index (served at /) declares the PWA manifest.
        response = Client().get("/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'rel="manifest"')


class TemplateStructureTests(TestCase):
    def test_divs_balanced_in_page_templates(self):
        """An extra </div> closes the app shell early and breaks layout (content falls out of <main>)."""
        import re
        from pathlib import Path

        from django.conf import settings

        root = Path(settings.BASE_DIR) / "templates"
        for path in root.rglob("*.html"):
            if path.name == "base.html":  # branches on auth state; balanced per branch, not in total
                continue
            text = re.sub(r"<!--.*?-->", "", path.read_text(), flags=re.S)
            for tag in ("div", "details"):
                self.assertEqual(
                    len(re.findall(rf"<{tag}\b", text)), len(re.findall(rf"</{tag}>", text)), f"unbalanced <{tag}> in {path.name}"
                )
