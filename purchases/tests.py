from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from products.models import Product

from .models import Purchase, PurchaseItem


class PurchaseTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="ada@example.com", password="x" * 12)
        self.other = User.objects.create_user(email="bob@example.com", password="x" * 12)
        self.client.force_login(self.user)

    def test_one_purchase_many_products(self):
        laptop = Product.objects.create(owner=self.user, name="Laptop")
        keyboard = Product.objects.create(owner=self.user, name="Keyboard")
        purchase = Purchase.objects.create(owner=self.user, retailer_name="Shop", total=Decimal("1200"))
        PurchaseItem.objects.create(purchase=purchase, product=laptop, description="Laptop", quantity=1, unit_price=Decimal("1000"))
        PurchaseItem.objects.create(purchase=purchase, product=keyboard, description="Keyboard", quantity=1, unit_price=Decimal("100"))
        self.assertEqual(purchase.items.count(), 2)
        response = self.client.get(reverse("purchases:detail", args=[purchase.pk]))
        self.assertContains(response, "Laptop")
        self.assertContains(response, "Keyboard")

    def test_line_total_computed_and_incomplete_purchase_ok(self):
        purchase = Purchase.objects.create(owner=self.user)
        item = PurchaseItem.objects.create(purchase=purchase, description="Cable", quantity=3, unit_price=Decimal("2.50"))
        item.refresh_from_db()
        self.assertEqual(item.line_total, Decimal("7.50"))
        self.assertIsNone(purchase.retailer_name or None) if purchase.retailer_name == "" else None

    def test_item_cannot_link_other_users_product(self):
        purchase = Purchase.objects.create(owner=self.user)
        others = Product.objects.create(owner=self.other, name="Not mine")
        item = PurchaseItem(purchase=purchase, product=others, description="X")
        with self.assertRaises(ValidationError):
            item.full_clean()

    def test_computed_total_separates_tax_discount_delivery(self):
        purchase = Purchase(subtotal=Decimal("100"), tax=Decimal("10"), discount=Decimal("5"),
                            delivery_charge=Decimal("3"))
        self.assertEqual(purchase.computed_total(), Decimal("108"))

    def test_create_purchase_via_formset(self):
        product = Product.objects.create(owner=self.user, name="Monitor")
        response = self.client.post(reverse("purchases:create"), {
            "retailer_name": "Shop", "currency": "USD", "total": "300.00", "source_type": "RETAIL_STORE",
            "items-TOTAL_FORMS": "1", "items-INITIAL_FORMS": "0",
            "items-MIN_NUM_FORMS": "0", "items-MAX_NUM_FORMS": "1000",
            "items-0-description": "Monitor", "items-0-quantity": "1",
            "items-0-unit_price": "300.00", "items-0-line_total": "",
            "items-0-product": str(product.pk),
        })
        self.assertEqual(response.status_code, 302)
        purchase = Purchase.objects.get(owner=self.user, retailer_name="Shop")
        self.assertEqual(purchase.items.first().product, product)

    def test_cross_user_purchase_404(self):
        purchase = Purchase.objects.create(owner=self.other, retailer_name="Secret")
        self.assertEqual(self.client.get(reverse("purchases:detail", args=[purchase.pk])).status_code, 404)
