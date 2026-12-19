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

    def test_lent_item_reminder_deduped(self):
        self.product.lent_to = "Rahul"
        self.product.lent_at = self.today
        self.product.lent_return_due = self.today + timedelta(days=2)
        self.product.save()
        first = generate_reminders(self.user)
        self.assertGreaterEqual(first, 1)
        self.assertEqual(Notification.objects.filter(user=self.user, notification_type=Notification.Type.LENT).count(), 1)
        generate_reminders(self.user)
        self.assertEqual(Notification.objects.filter(user=self.user, notification_type=Notification.Type.LENT).count(), 1)

    def test_user_created_reminder_api(self):
        import json

        self.client.force_login(self.user)
        r = self.client.post("/api/notifications/", json.dumps({"title": "API reminder"}), content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(Notification.objects.filter(user=self.user, title="API reminder").exists())

    def test_other_users_not_notified(self):
        other = User.objects.create_user(email="bob@example.com", password="x" * 12)
        Warranty.objects.create(product=self.product, provider="Maker",
                                start_date=self.today, end_date=self.today + timedelta(days=3))
        generate_reminders(other)
        self.assertEqual(Notification.objects.filter(user=other).count(), 0)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", SEALIT_BASE_URL="https://s.example")
class EmailDeliveryTests(TestCase):
    def setUp(self):
        from django.core import mail

        self.mail = mail
        self.user = User.objects.create_user(email="ada@example.com", password="x" * 12)
        self.today = timezone.localdate()

    def reminder(self, **kw):
        return Notification.objects.create(user=self.user, notification_type=Notification.Type.CUSTOM, title="Ring bell", **kw)

    def test_future_reminder_is_emailed_only_once_due(self):
        from .services import deliver_pending_emails

        n = self.reminder(due_date=self.today + timedelta(days=2))
        self.assertEqual(deliver_pending_emails(), 0)
        Notification.objects.filter(pk=n.pk).update(due_date=self.today)
        self.assertEqual(deliver_pending_emails(), 1)
        self.assertEqual(deliver_pending_emails(), 0)  # not twice
        self.assertIn("https://s.example/notifications", self.mail.outbox[0].body)
        n.refresh_from_db()
        self.assertIsNotNone(n.emailed_at)

    def test_failed_send_is_retried_then_gives_up(self):
        from unittest import mock

        from .services import EMAIL_MAX_ATTEMPTS, deliver_pending_emails

        n = self.reminder()
        with mock.patch("notifications.services.send_mail", side_effect=OSError("smtp down")):
            for _ in range(EMAIL_MAX_ATTEMPTS + 2):
                deliver_pending_emails()
        n.refresh_from_db()
        self.assertEqual((n.emailed_at, n.email_attempts, n.email_error), (None, EMAIL_MAX_ATTEMPTS, "smtp down"))
        self.assertEqual(deliver_pending_emails(), 0)

    def test_respects_opt_out(self):
        from .services import deliver_pending_emails

        User.objects.filter(pk=self.user.pk).update(email_notifications=False)
        self.reminder()
        self.assertEqual(deliver_pending_emails(), 0)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class ReturnWindowTests(TestCase):
    def test_reminder_only_inside_last_days_and_emailed(self):
        from django.core import mail

        from purchases.models import Purchase

        user = User.objects.create_user(email="r@example.com", password="x" * 12)
        today = timezone.localdate()
        Purchase.objects.create(owner=user, retailer_name="Far", return_by=today + timedelta(days=20))
        Purchase.objects.create(owner=user, retailer_name="Gone", return_by=today - timedelta(days=1))
        Purchase.objects.create(owner=user, retailer_name="Soon", return_by=today + timedelta(days=2))
        generate_reminders(user)
        generate_reminders(user)  # idempotent
        titles = list(Notification.objects.filter(user=user, notification_type="RETURN_WINDOW").values_list("title", flat=True))
        self.assertEqual(titles, ["Return window closing: Soon"])
        self.assertEqual(len(mail.outbox), 1)


class PushSubscriptionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="push@x.com", password="x" * 12)
        self.client.force_login(self.user)

    @override_settings(SEALIT_VAPID_PUBLIC_KEY="BTestPublicKey", SEALIT_VAPID_PRIVATE_KEY="-----BEGIN PRIVATE KEY-----\nFAKE\n-----END PRIVATE KEY-----\n")
    def test_subscribe_status_and_unsubscribe(self):
        import json

        subscription = {"endpoint": "https://push.example/abc", "keys": {"p256dh": "pk", "auth": "ak"}}
        r = self.client.post("/api/push/subscribe/", json.dumps({"subscription": subscription}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        status = self.client.get("/api/push/status/").json()
        self.assertTrue(status["enabled"])
        self.assertTrue(status["subscribed"])
        r = self.client.post("/api/push/unsubscribe/", json.dumps({"endpoint": "https://push.example/abc"}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(self.client.get("/api/push/status/").json()["subscribed"])

    @override_settings(SEALIT_VAPID_PUBLIC_KEY="BTestPublicKey", SEALIT_VAPID_PRIVATE_KEY="-----BEGIN PRIVATE KEY-----\nFAKE\n-----END PRIVATE KEY-----\n")
    def test_notify_sends_webpush_to_subscriptions(self):
        from unittest import mock

        from .models import PushSubscription
        from .services import notify

        PushSubscription.objects.create(user=self.user, endpoint="https://push.example/x", p256dh="pk", auth="ak")
        with mock.patch("pywebpush.webpush") as mocked:
            notify(self.user, Notification.Type.CUSTOM, "Hello push", "Body text", dedup_key="push-test-1")
        mocked.assert_called_once()
        info = mocked.call_args.kwargs["subscription_info"]
        self.assertEqual(info["endpoint"], "https://push.example/x")
        self.assertEqual(info["keys"]["p256dh"], "pk")
