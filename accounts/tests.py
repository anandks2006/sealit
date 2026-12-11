from django.test import TestCase
from django.urls import reverse

from products.models import Product

from .models import User

PASSWORD = "Str0ng!Passw0rd"


class AuthTests(TestCase):
    def test_register_creates_account_and_logs_in(self):
        response = self.client.post(reverse("accounts:register"), {
            "email": "ada@example.com", "display_name": "Ada",
            "password1": PASSWORD, "password2": PASSWORD,
        })
        self.assertRedirects(response, reverse("dashboard:home"))
        self.assertTrue(User.objects.filter(email="ada@example.com").exists())

    def test_register_duplicate_email_rejected(self):
        User.objects.create_user(email="ada@example.com", password=PASSWORD)
        response = self.client.post(reverse("accounts:register"), {
            "email": "ada@example.com", "password1": PASSWORD, "password2": PASSWORD,
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(User.objects.count(), 1)

    def test_login_logout_and_profile_update(self):
        user = User.objects.create_user(email="ada@example.com", password=PASSWORD, display_name="Ada")
        self.assertTrue(self.client.login(email="ada@example.com", password=PASSWORD))
        response = self.client.post(reverse("accounts:profile"), {
            "display_name": "Ada Lovelace", "preferred_currency": "GBP",
            "preferred_date_format": "YYYY-MM-DD", "timezone_name": "Europe/London",
            "warranty_reminder_days": 14,
        })
        user.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(user.display_name, "Ada Lovelace")
        self.assertEqual(user.preferred_currency, "GBP")

    def test_login_post_without_csrf_token_rejected(self):
        from django.test import Client

        csrf_client = Client(enforce_csrf_checks=True)
        response = csrf_client.post(reverse("accounts:login"), {
            "username": "ada@example.com", "password": PASSWORD,
        })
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
        from django.urls import reverse as _reverse

        user = User.objects.create_user(email="grace@example.com", password=None, display_name="Grace")
        self.assertFalse(user.has_usable_password())
        self.client.force_login(user)
        response = self.client.get(_reverse("accounts:profile"))
        self.assertContains(response, "Set a Sealit password")
        response = self.client.post(_reverse("accounts:set_password"), {
            "new_password1": PASSWORD, "new_password2": PASSWORD,
        })
        self.assertEqual(response.status_code, 302)
        user.refresh_from_db()
        self.assertTrue(user.has_usable_password())
        self.assertTrue(user.check_password(PASSWORD))

    def test_login_throttle_locks_after_five_failures(self):
        from django.core.cache import cache

        cache.clear()
        User.objects.create_user(email="ada@example.com", password=PASSWORD)
        client = self.client
        for _ in range(5):
            client.post(reverse("accounts:login"), {"username": "ada@example.com", "password": "wrong-password"})
        # even the correct password is now refused during lockout
        response = client.post(reverse("accounts:login"), {"username": "ada@example.com", "password": PASSWORD})
        self.assertContains(response, "Too many failed sign-in attempts")
        cache.clear()

    def test_wrong_password_rejected(self):
        User.objects.create_user(email="ada@example.com", password=PASSWORD)
        self.assertFalse(self.client.login(email="ada@example.com", password="wrong-password"))

    def test_delete_account_requires_confirmation_word(self):
        user = User.objects.create_user(email="ada@example.com", password=PASSWORD)
        Product.objects.create(owner=user, name="Toaster")
        self.client.force_login(user)
        response = self.client.post(reverse("accounts:delete_account"), {"confirmation": "yes"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(User.objects.filter(pk=user.pk).exists())
        response = self.client.post(reverse("accounts:delete_account"), {"confirmation": "DELETE"})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(User.objects.filter(pk=user.pk).exists())
        self.assertEqual(Product.objects.count(), 0)


class ExportTests(TestCase):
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
        response = self.client.get(reverse("accounts:export"))
        self.assertEqual(response.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            names = archive.namelist()
            self.assertIn("data.json", names)
            self.assertIn("manifest.json", names)
            self.assertTrue(any(n.startswith("evidence/") for n in names))
            data = archive.read("data.json").decode()
            self.assertIn("Camera", data)
        self.assertTrue(product.pk)
