from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from products.models import Product
from warranties.models import Warranty, WarrantyClaim

from .models import ServiceRecord


class ServiceRecordTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="ada@example.com", password="x" * 12)
        self.product = Product.objects.create(owner=self.user, name="Washer")
        self.client.force_login(self.user)

    def test_chronological_history_and_claim_link(self):
        today = timezone.localdate()
        warranty = Warranty.objects.create(product=self.product, provider="Maker", end_date=today + timedelta(days=365))
        claim = WarrantyClaim.objects.create(warranty=warranty, claim_reference="CL-1")
        ServiceRecord.objects.create(product=self.product, service_date=today - timedelta(days=30), service_type="REPAIR", warranty_claim=claim)
        ServiceRecord.objects.create(product=self.product, service_date=today, service_type="CLEANING")
        dates = [s.service_date for s in self.product.service_records.all()]
        self.assertEqual(dates, sorted(dates, reverse=True))

    def test_claim_for_other_product_rejected(self):
        other_product = Product.objects.create(owner=self.user, name="Dryer")
        warranty = Warranty.objects.create(product=other_product, provider="Maker")
        claim = WarrantyClaim.objects.create(warranty=warranty)
        record = ServiceRecord(product=self.product, service_date=timezone.localdate(), warranty_claim=claim)
        with self.assertRaises(ValidationError):
            record.full_clean()

    def test_create_via_api_and_cross_user_scope(self):
        import json

        response = self.client.post("/api/service/", json.dumps({
            "product_id": self.product.pk, "service_type": "REPAIR", "service_date": "2026-12-01",
            "provider": "FixIt", "currency": "USD",
        }), content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(ServiceRecord.objects.filter(product=self.product, provider="FixIt").exists())

        other = User.objects.create_user(email="bob@example.com", password="x" * 12)
        ServiceRecord.objects.create(product=Product.objects.create(owner=other, name="X"), service_date=timezone.localdate())
        listed = self.client.get("/api/service/").json()["results"]
        self.assertEqual([r["provider"] for r in listed], ["FixIt"])  # other user's records invisible
