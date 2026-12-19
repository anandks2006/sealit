from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from products.models import Product

from .models import Warranty, WarrantyClaim, WarrantyStatus


class WarrantyStatusTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="ada@example.com", password="x" * 12)
        self.product = Product.objects.create(owner=self.user, name="TV")
        self.today = timezone.localdate()

    def make(self, **kw):
        return Warranty.objects.create(product=self.product, provider="Maker", **kw)

    def test_active(self):
        w = self.make(start_date=self.today - timedelta(days=10), end_date=self.today + timedelta(days=300))
        self.assertEqual(w.computed_status(), WarrantyStatus.ACTIVE)

    def test_expiring_soon(self):
        w = self.make(start_date=self.today, end_date=self.today + timedelta(days=10))
        self.assertEqual(w.computed_status(), WarrantyStatus.EXPIRING_SOON)

    def test_expired_and_unknown_are_distinct(self):
        expired = self.make(start_date=self.today - timedelta(days=100), end_date=self.today - timedelta(days=1))
        unknown = self.make(start_date=self.today - timedelta(days=5))
        self.assertEqual(expired.computed_status(), WarrantyStatus.EXPIRED)
        self.assertEqual(unknown.computed_status(), WarrantyStatus.UNKNOWN)

    def test_not_started_and_cancelled(self):
        future = self.make(start_date=self.today + timedelta(days=30), end_date=self.today + timedelta(days=400))
        self.assertEqual(future.computed_status(), WarrantyStatus.NOT_STARTED)
        cancelled = self.make(cancelled=True, end_date=self.today + timedelta(days=10))
        self.assertEqual(cancelled.computed_status(), WarrantyStatus.CANCELLED)

    def test_status_is_never_stale(self):
        """Regression: status used to be stored and went stale once end_date passed."""
        w = self.make(end_date=self.today + timedelta(days=100))
        self.assertEqual(w.computed_status(), WarrantyStatus.ACTIVE)
        self.assertEqual(w.computed_status(self.today + timedelta(days=101)), WarrantyStatus.EXPIRED)
        self.assertFalse(hasattr(w, "status"))

    def test_end_before_start_rejected(self):
        w = Warranty(product=self.product, start_date=self.today, end_date=self.today - timedelta(days=1))
        with self.assertRaises(ValidationError):
            w.full_clean()

    def test_claim_in_progress_reflected_in_status(self):
        w = self.make(start_date=self.today, end_date=self.today + timedelta(days=200))
        WarrantyClaim.objects.create(warranty=w, claim_reference="C1", status=WarrantyClaim.Status.IN_PROGRESS)
        w.refresh_from_db()
        self.assertEqual(w.computed_status(), WarrantyStatus.CLAIM_IN_PROGRESS)

    def test_multiple_coverages_per_product(self):
        self.make(coverage_type="MANUFACTURER", end_date=self.today + timedelta(days=365))
        self.make(coverage_type="EXTENDED", end_date=self.today + timedelta(days=730))
        self.assertEqual(self.product.warranties.count(), 2)

    def test_claim_product_must_match_warranty_product(self):
        w = self.make(end_date=self.today + timedelta(days=365))
        other_product = Product.objects.create(owner=self.user, name="Other")
        claim = WarrantyClaim(warranty=w, product=other_product)
        with self.assertRaises(ValidationError):
            claim.full_clean()

    def test_registration_deadline_reminder_and_mark_registered(self):
        import json

        from notifications.models import Notification
        from notifications.services import generate_reminders

        self.client.force_login(self.user)
        warranty = self.make(end_date=self.today + timedelta(days=365))
        warranty.registration_deadline = self.today + timedelta(days=3)
        warranty.registration_url = "https://maker.example/register"
        warranty.save()
        generate_reminders(self.user)
        notes = Notification.objects.filter(user=self.user, notification_type=Notification.Type.REGISTRATION)
        self.assertEqual(notes.count(), 1)
        generate_reminders(self.user)  # deduped
        self.assertEqual(Notification.objects.filter(user=self.user, notification_type=Notification.Type.REGISTRATION).count(), 1)

        r = self.client.post(f"/api/warranties/{warranty.pk}/registered/", json.dumps({}), content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["registered_at"], str(self.today))
        # already-registered warranties no longer remind (new deadline would)
        warranty.refresh_from_db()
        warranty.registration_deadline = self.today + timedelta(days=1)
        warranty.save()
        generate_reminders(self.user)
        self.assertEqual(Notification.objects.filter(user=self.user, notification_type=Notification.Type.REGISTRATION).count(), 1)

    def test_cross_user_warranty_not_listed_via_api(self):
        other = User.objects.create_user(email="bob@example.com", password="x" * 12)
        theirs = Warranty.objects.create(product=Product.objects.create(owner=other, name="X"), provider="P")
        mine = self.make(end_date=self.today + timedelta(days=30))
        self.client.force_login(self.user)
        ids = [row["id"] for row in self.client.get("/api/warranties/").json()["results"]]
        self.assertIn(mine.pk, ids)
        self.assertNotIn(theirs.pk, ids)
