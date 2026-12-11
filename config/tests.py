from django.test import Client, SimpleTestCase, TestCase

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
        self.assertIn("sealit-v2", body)

    def test_login_page_links_manifest(self):
        response = Client().get("/accounts/login/")
        self.assertContains(response, 'rel="manifest"')
