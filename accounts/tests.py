"""Account tests via the JSON API (the React app is the only frontend;
page-level flows moved to /api/* — see api.tests for more)."""
import json

from django.core.cache import cache
from django.test import Client, TestCase
from django.urls import reverse

from products.models import Product

from .models import User

PASSWORD = "Str0ng!Passw0rd"


def api_post(client, path, payload):
    return client.post(path, json.dumps(payload), content_type="application/json")


class AuthApiTests(TestCase):
    def test_register_creates_account_and_logs_in(self):
        response = api_post(self.client, "/api/register/", {
            "email": "ada@example.com", "display_name": "Ada",
            "password1": PASSWORD, "password2": PASSWORD,
        })
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(User.objects.filter(email="ada@example.com").exists())
        self.assertEqual(self.client.get("/api/session/").json()["user"]["email"], "ada@example.com")

    def test_register_duplicate_email_rejected(self):
        User.objects.create_user(email="ada@example.com", password=PASSWORD)
        response = api_post(self.client, "/api/register/", {
            "email": "ada@example.com", "password1": PASSWORD, "password2": PASSWORD,
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(User.objects.count(), 1)

    def test_login_logout_and_profile_update(self):
        user = User.objects.create_user(email="ada@example.com", password=PASSWORD, display_name="Ada")
        self.assertTrue(self.client.login(email="ada@example.com", password=PASSWORD))
        response = api_post(self.client, "/api/profile/", {
            "display_name": "Ada Lovelace", "preferred_currency": "GBP",
            "preferred_date_format": "YYYY-MM-DD", "timezone_name": "Europe/London",
            "warranty_reminder_days": 14,
        })
        self.assertEqual(response.status_code, 200, response.content)
        user.refresh_from_db()
        self.assertEqual(user.display_name, "Ada Lovelace")
        self.assertEqual(user.preferred_currency, "GBP")
        self.assertEqual(api_post(self.client, "/api/logout/", {}).status_code, 200)

    def test_login_post_without_csrf_token_rejected(self):
        csrf_client = Client(enforce_csrf_checks=True)
        response = csrf_client.post("/api/login/", {"email": "ada@example.com", "password": PASSWORD},
                                    content_type="application/json")
        self.assertEqual(response.status_code, 403)

    def test_avatar_served_to_owner_only(self):
        from django.core.files.base import ContentFile

        user = User.objects.create_user(email="ada@example.com", password=PASSWORD)
        user.profile_photo.save("me.jpg", ContentFile(b"fake-jpeg-bytes"), save=True)
        self.client.force_login(user)
        response = self.client.get(reverse("accounts:avatar"))
        self.assertEqual(response.status_code, 200)
        other = User.objects.create_user(email="bob@example.com", password=PASSWORD)
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse("accounts:avatar")).status_code, 404)

    def test_passwordless_google_user_can_set_password(self):
        user = User.objects.create_user(email="grace@example.com", password=None, display_name="Grace")
        self.assertFalse(user.has_usable_password())
        self.client.force_login(user)
        self.assertFalse(self.client.get("/api/profile/").json()["has_usable_password"])
        response = api_post(self.client, "/api/set-password/", {
            "new_password1": PASSWORD, "new_password2": PASSWORD,
        })
        self.assertEqual(response.status_code, 200, response.content)
        user.refresh_from_db()
        self.assertTrue(user.has_usable_password())
        self.assertTrue(user.check_password(PASSWORD))

    def test_login_throttle_locks_after_five_failures(self):
        cache.clear()
        User.objects.create_user(email="ada@example.com", password=PASSWORD)
        for _ in range(5):
            api_post(self.client, "/api/login/", {"email": "ada@example.com", "password": "wrong-password"})
        response = api_post(self.client, "/api/login/", {"email": "ada@example.com", "password": PASSWORD})
        self.assertEqual(response.status_code, 429)
        cache.clear()

    def test_wrong_password_rejected(self):
        User.objects.create_user(email="ada@example.com", password=PASSWORD)
        self.assertFalse(self.client.login(email="ada@example.com", password="wrong-password"))

    def test_delete_account_requires_confirmation_word(self):
        user = User.objects.create_user(email="ada@example.com", password=PASSWORD)
        Product.objects.create(owner=user, name="Toaster")
        self.client.force_login(user)
        response = api_post(self.client, "/api/delete-account/", {"confirmation": "yes"})
        self.assertEqual(response.status_code, 400)
        self.assertTrue(User.objects.filter(pk=user.pk).exists())
        response = api_post(self.client, "/api/delete-account/", {"confirmation": "DELETE"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(User.objects.filter(pk=user.pk).exists())
        self.assertEqual(Product.objects.count(), 0)


class ExportApiTests(TestCase):
    def test_export_zip_contains_records_and_files(self):
        import io
        import zipfile

        from django.core.files.uploadedfile import SimpleUploadedFile

        from evidence.services import create_evidence

        user = User.objects.create_user(email="ada@example.com", password=PASSWORD)
        self.client.force_login(user)
        product = Product.objects.create(owner=user, name="Camera", brand="Canon")
        create_evidence(user, title="Receipt", raw_text="Total 10.00", uploads=[
            SimpleUploadedFile("receipt.txt", b"Total 10.00\n", content_type="text/plain")
        ])
        response = self.client.get("/api/export/")
        self.assertEqual(response.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            names = archive.namelist()
            self.assertIn("data.json", names)
            self.assertIn("manifest.json", names)
            self.assertTrue(any(n.startswith("evidence/") for n in names))
            data = archive.read("data.json").decode()
            self.assertIn("Camera", data)
        self.assertTrue(product.pk)


class ExportCompletenessTests(TestCase):
    def test_export_includes_identifiers_events_and_reports_missing_files(self):
        import io
        import json
        import zipfile

        from products.models import ProductEvent, ProductIdentifier

        user = User.objects.create_user(email="ada@example.com", password=PASSWORD)
        self.client.force_login(user)
        p = Product.objects.create(owner=user, name="Camera")
        p.image.name = "product-images/gone.jpg"  # file never existed on disk
        p.save()
        ProductIdentifier.objects.create(product=p, identifier_value="SERIAL-XYZ")
        ProductEvent.objects.create(product=p, event_date="2026-01-01", description="moved")
        with zipfile.ZipFile(io.BytesIO(self.client.get("/api/export/").content)) as z:
            data = json.loads(z.read("data.json"))
            manifest = json.loads(z.read("manifest.json"))
        self.assertIn("SERIAL-XYZ", json.dumps(data["product_identifiers"]))
        self.assertEqual(len(data["product_events"]), 1)
        self.assertEqual(manifest["missing_files"], ["product-images/gone.jpg"])

    def test_delete_account_removes_product_image_files(self):
        from django.core.files.base import ContentFile

        user = User.objects.create_user(email="ada@example.com", password=PASSWORD)
        self.client.force_login(user)
        p = Product.objects.create(owner=user, name="Camera")
        p.image.save("x.jpg", ContentFile(b"\xff\xd8\xff jpeg"), save=True)
        path = p.image.path
        import os

        self.assertTrue(os.path.exists(path))
        self.client.post("/api/delete-account/", {"confirmation": "DELETE"}, content_type="application/json",
                         HTTP_X_CSRFTOKEN=self.client.cookies["csrftoken"].value if "csrftoken" in self.client.cookies else "")
        self.assertFalse(os.path.exists(path))
