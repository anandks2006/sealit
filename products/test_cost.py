from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase

from accounts.models import User
from products.cost import ownership_cost
from products.models import Product
from purchases.models import Purchase, PurchaseItem
from servicing.models import ServiceRecord


class CostTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("c@x.com", "pw-Aa1!xyz")
        self.today = date(2026, 6, 1)
        self.product = Product.objects.create(owner=self.user, name="Washer")

    def buy(self, total, days_ago, currency="USD"):
        purchase = Purchase.objects.create(owner=self.user, total=total, currency=currency,
                                           purchase_date=self.today - timedelta(days=days_ago))
        PurchaseItem.objects.create(purchase=purchase, product=self.product, description="Washer")

    def test_price_repairs_and_per_year(self):
        self.buy("500.00", 730)
        ServiceRecord.objects.create(product=self.product, service_date=self.today, cost="100.00", currency="USD")
        c = ownership_cost(self.product, self.today)
        self.assertEqual((c["price"], c["service_costs"], c["total"]), (Decimal("500.00"), Decimal("100.00"), Decimal("600.00")))
        self.assertEqual((c["years"], c["per_year"], c["repair_share"], c["advice"]), (Decimal("2.0"), Decimal("300.21"), 20, ""))

    def test_advice_when_repairs_pass_half_the_price(self):
        self.buy("200.00", 400)
        ServiceRecord.objects.create(product=self.product, service_date=self.today, cost="120.00", currency="USD")
        self.assertIn("60%", ownership_cost(self.product, self.today)["advice"])

    def test_other_currency_is_flagged_not_converted(self):
        self.buy("200.00", 400)
        ServiceRecord.objects.create(product=self.product, service_date=self.today, cost="999.00", currency="EUR")
        c = ownership_cost(self.product, self.today)
        self.assertEqual((c["service_costs"], c["other_currency_entries"]), (Decimal("0"), 1))

    def test_nothing_known_gives_no_total(self):
        self.assertIsNone(ownership_cost(self.product, self.today)["total"])
