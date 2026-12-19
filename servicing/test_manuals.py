from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.utils import timezone

from accounts.models import User
from products.models import Product
from servicing.manuals import extract_candidates
from servicing.models import MaintenanceTask

MANUAL = """User manual — AquaPure kettle.

Maintenance schedule. Replace the water filter every 6 months to keep water tasting clean.
Descale the kettle every 3 months using descaling solution. It is recommended to lubricate
the bearings quarterly. Clean the lint trap daily after each use. Replace the water filter
every 6 months when the indicator lights up. Check the drive belt every 12 months for cracks
and replace it if worn. The warranty is valid for 2 years from the purchase date.
"""


class ManualExtractionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("man@x.com", "pw-Aa1!xyz")
        self.other = User.objects.create_user("man2@x.com", "pw-Aa1!xyz")
        self.product = Product.objects.create(owner=self.user, name="AquaPure Kettle")
        self.c = Client()
        self.c.force_login(self.user)

    def test_rules_find_intervals_dedupe_and_skip_warranty_prose(self):
        candidates = extract_candidates(MANUAL)
        by_interval = {}
        for cand in candidates:
            by_interval.setdefault(cand["interval_days"], []).append(cand)
        self.assertIn(180, by_interval)   # filter every 6 months
        self.assertIn(90, by_interval)    # descale 3 months / lubricate quarterly
        self.assertIn(1, by_interval)     # clean lint trap daily
        self.assertIn(360, by_interval)   # drive belt yearly
        # duplicate filter sentence collapses to one candidate with that interval+title
        filter_titles = [c["title"] for c in by_interval[180]]
        self.assertEqual(len(filter_titles), 1, filter_titles)
        self.assertIn("filter", filter_titles[0].lower())
        # warranty sentence has no action+interval pairing -> never a candidate
        for cand in candidates:
            self.assertNotIn("warranty", cand["title"].lower())
        belt = by_interval[360][0]
        self.assertEqual(belt["kind"], "consumable")
        self.assertIn("belt", belt["title"].lower())

    def test_extract_endpoint_previews_without_creating(self):
        up = SimpleUploadedFile("manual.txt", MANUAL.encode(), content_type="text/plain")
        r = self.c.post(f"/api/products/{self.product.pk}/manual/extract/", {"manual": up})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertGreaterEqual(r.json()["count"], 4)
        self.assertEqual(MaintenanceTask.objects.count(), 0)

    def test_create_tasks_dedupes_and_foreign_is_404(self):
        tasks = [
            {"title": "Replace water filter every 180 days", "interval_days": 180},
            {"title": "Descale every 90 days", "interval_days": 90},
            {"title": "", "interval_days": 30},
            {"title": "Bad interval", "interval_days": 99999},
        ]
        r = self.c.post(f"/api/products/{self.product.pk}/manual/tasks/", {"tasks": tasks},
                        content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(len(r.json()["created"]), 2)
        self.assertEqual(r.json()["skipped"], 2)
        self.assertEqual(MaintenanceTask.objects.count(), 2)
        task = MaintenanceTask.objects.get(title__startswith="Replace")
        self.assertEqual(task.next_due, timezone.localdate() + __import__("datetime").timedelta(days=180))

        # same selection again -> all skipped as duplicates
        r = self.c.post(f"/api/products/{self.product.pk}/manual/tasks/", {"tasks": tasks[:2]},
                        content_type="application/json")
        self.assertEqual(r.json()["skipped"], 2)
        self.assertEqual(MaintenanceTask.objects.count(), 2)

        intruder = Client()
        intruder.force_login(self.other)
        self.assertEqual(intruder.post(f"/api/products/{self.product.pk}/manual/tasks/",
                                       {"tasks": tasks[:1]}, content_type="application/json").status_code, 404)
        up = SimpleUploadedFile("manual.txt", MANUAL.encode(), content_type="text/plain")
        self.assertEqual(intruder.post(f"/api/products/{self.product.pk}/manual/extract/",
                                       {"manual": up}).status_code, 404)

    def test_bad_upload_rejected(self):
        up = SimpleUploadedFile("manual.docx", b"nope", content_type="application/octet-stream")
        r = self.c.post(f"/api/products/{self.product.pk}/manual/extract/", {"manual": up})
        self.assertEqual(r.status_code, 400)
        r = self.c.post(f"/api/products/{self.product.pk}/manual/extract/", {})
        self.assertEqual(r.status_code, 400)
