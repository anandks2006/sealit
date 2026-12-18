from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from products.models import Product
from purchases.models import Purchase
from servicing.models import MaintenanceTask, ServiceRecord
from warranties.models import Warranty


class FeatureTests(TestCase):
    def setUp(self):
        self.u = User.objects.create_user(email="a@x.com", password="Zq9!vLm2#xKp")
        self.o = User.objects.create_user(email="b@x.com", password="Zq9!vLm2#xKp")
        self.client.login(username="a@x.com", password="Zq9!vLm2#xKp")
        self.today = timezone.localdate()
        self.p = Product.objects.create(owner=self.u, name="Kettle, Pro; v2", brand="Acme")
        Warranty.objects.create(product=self.p, provider="Acme", end_date=self.today + timedelta(days=30), reference_number="REF-777")
        Purchase.objects.create(owner=self.u, retailer_name="Croma", purchase_date=date(2024, 3, 5), total=Decimal("100"), currency="INR",
                                return_by=self.today + timedelta(days=5))
        Purchase.objects.create(owner=self.u, retailer_name="Croma", purchase_date=date(2024, 3, 9), total=Decimal("50"), currency="INR")
        Purchase.objects.create(owner=self.u, retailer_name="Amazon", purchase_date=date(2024, 5, 1), total=Decimal("20"), currency="USD")
        Purchase.objects.create(owner=self.u, retailer_name="Croma", purchase_date=date(2023, 1, 1), total=Decimal("999"), currency="INR")
        ServiceRecord.objects.create(product=self.p, service_date=date(2024, 6, 1), cost=Decimal("30"), currency="INR")
        MaintenanceTask.objects.create(product=self.p, title="Descale", interval_days=90, next_due=self.today + timedelta(days=10))
        Product.objects.create(owner=self.o, name="Secret Kettle")

    def test_search_finds_across_types_and_stays_private(self):
        r = self.client.get("/api/search/?q=REF-777").json()["results"]
        self.assertEqual([x["kind"] for x in r], ["Warranty"])
        kinds = {x["kind"] for x in self.client.get("/api/search/?q=croma").json()["results"]}
        self.assertEqual(kinds, {"Purchase"})
        self.assertEqual(self.client.get("/api/search/?q=Secret").json()["results"], [])
        self.assertEqual(self.client.get("/api/search/?q=a").json()["results"], [])

    def test_report_is_per_currency_and_per_year(self):
        d = self.client.get("/api/reports/?year=2024").json()
        by = {c["currency"]: c for c in d["currencies"]}
        self.assertEqual(by["INR"]["spent"], "150.00")
        self.assertEqual(by["INR"]["repairs"], "30.00")
        self.assertEqual(by["INR"]["top_retailers"][0], {"name": "Croma", "total": "150.00"})
        self.assertEqual(by["INR"]["months"][2], "150.00")
        self.assertEqual(by["USD"]["spent"], "20.00")
        self.assertEqual(d["years"], [2024, 2023])
        self.assertEqual(self.client.get("/api/reports/?year=x").status_code, 400)

    def test_calendar_feed(self):
        url = self.client.get("/api/calendar/").json()["url"]
        path = url[url.index("/calendar/"):]
        anon = self.client_class()
        r = anon.get(path)
        self.assertEqual(r.status_code, 200)
        body = r.content.decode()
        self.assertIn("SUMMARY:Warranty ends: Kettle\\, Pro\\; v2", body)
        self.assertIn("Return window closes: Croma", body)
        self.assertIn("Descale: Kettle", body)
        self.assertNotIn("Secret Kettle", body)
        self.assertTrue(all(len(line.encode()) <= 75 for line in body.split("\r\n")))
        # regenerate kills the old link
        self.assertEqual(self.client.get("/api/calendar/regenerate/").status_code, 405)
        new = self.client.post("/api/calendar/regenerate/").json()["url"]
        self.assertNotEqual(new, url)
        self.assertEqual(anon.get(path).status_code, 404)
        self.assertEqual(anon.get("/calendar/short.ics").status_code, 404)
