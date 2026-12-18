from datetime import timedelta

from django.core import mail
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from accounts.models import User
from notifications.models import Notification
from notifications.services import generate_reminders
from products.models import Product
from servicing.models import MaintenanceTask, ServiceRecord


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class MaintenanceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("m@x.com", "pw-Aa1!xyz")
        self.other = User.objects.create_user("n@x.com", "pw-Aa1!xyz")
        self.product = Product.objects.create(owner=self.user, name="Kettle")
        self.today = timezone.localdate()
        self.c = Client()
        self.c.force_login(self.user)

    def test_create_then_done_logs_service_and_reschedules(self):
        r = self.c.post(f"/api/products/{self.product.pk}/maintenance/", {"title": "Descale", "interval_days": 90},
                        content_type="application/json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["next_due"], (self.today + timedelta(days=90)).isoformat())
        task = MaintenanceTask.objects.get()
        done = self.c.post(f"/api/maintenance/{task.pk}/done/")
        self.assertEqual(done.json()["next_due"], (self.today + timedelta(days=90)).isoformat())
        record = ServiceRecord.objects.get()
        self.assertEqual((record.service_type, record.work_performed, record.service_date), ("MAINTENANCE", "Descale", self.today))

    def test_bad_input_and_other_users(self):
        url = f"/api/products/{self.product.pk}/maintenance/"
        self.assertEqual(self.c.post(url, {"title": "", "interval_days": 5}, content_type="application/json").status_code, 400)
        self.assertEqual(self.c.post(url, {"title": "x", "interval_days": 0}, content_type="application/json").status_code, 400)
        task = MaintenanceTask.objects.create(product=self.product, title="x", interval_days=30, next_due=self.today)
        intruder = Client()
        intruder.force_login(self.other)
        self.assertEqual(intruder.get(url).status_code, 404)
        self.assertEqual(intruder.post(f"/api/maintenance/{task.pk}/done/").status_code, 404)
        self.assertEqual(intruder.post(f"/api/maintenance/{task.pk}/delete/").status_code, 404)

    def test_reminder_when_due_soon_once_per_due_date_and_emailed(self):
        MaintenanceTask.objects.create(product=self.product, title="Descale", interval_days=30, next_due=self.today + timedelta(days=2))
        MaintenanceTask.objects.create(product=self.product, title="Far", interval_days=30, next_due=self.today + timedelta(days=40))
        generate_reminders(self.user)
        generate_reminders(self.user)
        titles = list(Notification.objects.filter(user=self.user, notification_type="MAINTENANCE").values_list("title", flat=True))
        self.assertEqual(titles, ["Descale: Kettle"])
        self.assertEqual(len(mail.outbox), 1)
        task = MaintenanceTask.objects.get(title="Descale")
        task.mark_done()  # next cycle gets a fresh dedup key
        MaintenanceTask.objects.filter(pk=task.pk).update(next_due=self.today + timedelta(days=1))
        generate_reminders(self.user)
        self.assertEqual(Notification.objects.filter(user=self.user, notification_type="MAINTENANCE").count(), 2)
