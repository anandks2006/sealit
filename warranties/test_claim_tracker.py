from datetime import timedelta

from django.core import mail
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from accounts.models import User
from notifications.models import Notification
from notifications.services import generate_reminders
from products.models import Product
from warranties.models import Warranty, WarrantyClaim


def post(c, url, data=None):
    return c.post(url, data or {}, content_type="application/json")


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class ClaimTrackerTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("c@x.com", "pw-Aa1!xyz")
        self.product = Product.objects.create(owner=self.user, name="Phone")
        self.today = timezone.localdate()
        self.c = Client()
        self.c.force_login(self.user)
        self.w = Warranty.objects.create(product=self.product, provider="MakerCare", start_date=self.today - timedelta(days=30),
                                         end_date=self.today + timedelta(days=300))

    def start(self):
        return post(self.c, "/api/claims/", {"warranty_id": self.w.pk, "description": "Screen dead", "claim_reference": "R-1"}).json()

    def test_create_warranty_via_api_validates(self):
        ok = post(self.c, "/api/warranties/", {"product_id": self.product.pk, "provider": "X", "start_date": "2026-01-01", "end_date": "2027-01-01"})
        self.assertEqual(ok.status_code, 201)
        bad = post(self.c, "/api/warranties/", {"product_id": self.product.pk, "start_date": "2027-01-01", "end_date": "2026-01-01"})
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(post(self.c, "/api/warranties/", {"product_id": 99999}).status_code, 400)

    def test_claim_lifecycle_and_timeline(self):
        claim = self.start()
        self.assertEqual((claim["status"], claim["open"], claim["follow_up_on"]), ("SUBMITTED", True, (self.today + timedelta(days=7)).isoformat()))
        post(self.c, f"/api/claims/{claim['id']}/update/", {"status": "IN_PROGRESS", "note": "Sent the phone in"})
        done = post(self.c, f"/api/claims/{claim['id']}/update/", {"status": "RESOLVED", "note": "Replaced", "resolution": "New unit"}).json()
        self.assertEqual((done["open"], done["follow_up_on"], done["resolution"]), (False, None, "New unit"))
        detail = self.c.get(f"/api/claims/{claim['id']}/").json()
        self.assertEqual([u["status"] for u in detail["updates"]], ["SUBMITTED", "IN_PROGRESS", "RESOLVED"])

    def test_validation(self):
        claim = self.start()
        url = f"/api/claims/{claim['id']}/update/"
        self.assertEqual(post(self.c, url, {}).status_code, 400)
        self.assertEqual(post(self.c, url, {"status": "NOPE"}).status_code, 400)
        self.assertEqual(post(self.c, "/api/claims/", {"warranty_id": 99999}).status_code, 400)

    def test_followup_reminder_only_when_due_open_once_and_emailed(self):
        claim = WarrantyClaim.objects.create(warranty=self.w, product=self.product, follow_up_on=self.today)
        WarrantyClaim.objects.create(warranty=self.w, product=self.product, follow_up_on=self.today + timedelta(days=5))
        WarrantyClaim.objects.create(warranty=self.w, product=self.product, status="RESOLVED", follow_up_on=self.today)
        generate_reminders(self.user)
        generate_reminders(self.user)
        got = Notification.objects.filter(user=self.user, notification_type="CLAIM_FOLLOWUP")
        self.assertEqual(got.count(), 1)
        self.assertEqual(got.get().related_object_id, str(claim.pk))
        self.assertEqual(len(mail.outbox), 1)
        # logging an update pushes the next chase a week out, so it won't fire again today
        post(self.c, f"/api/claims/{claim.pk}/update/", {"note": "Called, waiting"})
        claim.refresh_from_db()
        self.assertEqual(claim.follow_up_on, self.today + timedelta(days=7))

    def test_other_user_cannot_see_or_change(self):
        claim = self.start()
        other = Client()
        other.force_login(User.objects.create_user("o@x.com", "pw-Aa1!xyz"))
        self.assertEqual(other.get(f"/api/claims/{claim['id']}/").status_code, 404)
        self.assertEqual(post(other, f"/api/claims/{claim['id']}/update/", {"note": "x"}).status_code, 404)
        self.assertEqual(other.get("/api/claims/").json()["results"], [])
        self.assertEqual(post(other, "/api/claims/", {"warranty_id": self.w.pk}).status_code, 400)

    def test_today_lists_open_claims(self):
        self.start()
        self.assertEqual(self.c.get("/api/today/").json()["claims"][0]["product"], "Phone")
