from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import User
from products.models import Product
from warranties.models import Warranty

from .models import Notification
from .services import generate_reminders, notify


class ReminderTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="ada@example.com", password="x" * 12)
        self.product = Product.objects.create(owner=self.user, name="TV")
        self.today = timezone.localdate()

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_expiring_reminder_created_once(self):
        Warranty.objects.create(product=self.product, provider="Maker",
                                start_date=self.today, end_date=self.today + timedelta(days=10))
        first = generate_reminders(self.user)
        second = generate_reminders(self.user)
        self.assertGreaterEqual(first, 1)
        self.assertEqual(second, 0)  # idempotent (NOTIF-03)
        self.assertEqual(
            Notification.objects.filter(user=self.user, notification_type=Notification.Type.WARRANTY_EXPIRING).count(), 1
        )

    def test_expired_reminder_and_unknown_silence(self):
        Warranty.objects.create(product=self.product, provider="Maker",
                                start_date=self.today - timedelta(days=90), end_date=self.today - timedelta(days=5))
        Warranty.objects.create(product=self.product, provider="Mystery",
                                coverage_type="EXTENDED")  # no dates -> UNKNOWN, no expiry reminder
        generate_reminders(self.user)
        types = set(Notification.objects.filter(user=self.user).values_list("notification_type", flat=True))
        self.assertIn(Notification.Type.WARRANTY_EXPIRED, types)
        titles = " ".join(Notification.objects.filter(user=self.user).values_list("title", flat=True))
        self.assertNotIn("Mystery", titles)

    def test_email_notifications_can_be_disabled(self):
        self.user.email_notifications = False
        self.user.save()
        with override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
            from django.core import mail

            notify(self.user, Notification.Type.WARRANTY_EXPIRING, "Soon", dedup_key="x1")
            self.assertEqual(len(mail.outbox), 0)

    def test_user_created_reminder(self):
        import json

        self.client.force_login(self.user)
        response = self.client.post("/api/notifications/", json.dumps({
            "title": "Service the bike", "message": "Chain + brakes",
            "due_date": (self.today + timedelta(days=7)).isoformat(),
            "notification_type": "MAINTENANCE",
        }), content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        reminder = Notification.objects.get(user=self.user, title="Service the bike")
        self.assertEqual(reminder.notification_type, Notification.Type.MAINTENANCE)
        self.assertEqual(reminder.due_date, self.today + timedelta(days=7))

    def test_other_users_not_notified(self):
        other = User.objects.create_user(email="bob@example.com", password="x" * 12)
        Warranty.objects.create(product=self.product, provider="Maker",
                                start_date=self.today, end_date=self.today + timedelta(days=3))
        generate_reminders(other)
        self.assertEqual(Notification.objects.filter(user=other).count(), 0)
