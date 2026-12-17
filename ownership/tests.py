from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from products.models import Product, ProductStatus

from django.urls import reverse

from .models import OwnershipEventType, TransferStatus
from .services import (
    accept_transfer,
    cancel_transfer,
    create_transfer,
    current_owner_description,
    ownership_timeline,
    record_ownership_event,
    reject_transfer,
)


class OwnershipTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="ada@example.com", password="x" * 12, display_name="Ada")
        self.product = Product.objects.create(owner=self.user, name="Bike", acquisition_type="GIFT")
        self.today = timezone.localdate()

    def test_gift_registration_and_current_owner(self):
        record_ownership_event(
            self.product, recorded_by=self.user,
            event_type=OwnershipEventType.GIFT, event_date=self.today - timedelta(days=10),
            previous_owner_description="Aunt May", new_owner_description="Ada",
        )
        self.assertEqual(current_owner_description(self.product), "Ada")

    def test_transfer_preserves_history_and_updates_current_owner(self):
        record_ownership_event(self.product, recorded_by=self.user, event_type=OwnershipEventType.INITIAL_ACQUISITION,
                               event_date=self.today - timedelta(days=100), new_owner_description="Ada")
        record_ownership_event(self.product, recorded_by=self.user, event_type=OwnershipEventType.TRANSFER,
                               event_date=self.today - timedelta(days=5), previous_owner_description="Ada",
                               new_owner_description="Sam (no Sealit account)")
        timeline = ownership_timeline(self.product)
        self.assertEqual(len(timeline), 2)
        self.assertEqual(timeline[0].event_type, OwnershipEventType.INITIAL_ACQUISITION)
        self.assertEqual(current_owner_description(self.product), "Sam (no Sealit account)")

    def test_disposal_marks_product_disposed_without_erasing(self):
        record_ownership_event(self.product, recorded_by=self.user, event_type=OwnershipEventType.DISPOSAL,
                               event_date=self.today, new_owner_description="Disposed")
        self.product.refresh_from_db()
        self.assertEqual(self.product.current_status, ProductStatus.DISPOSED)
        self.assertEqual(self.product.ownership_events.count(), 1)

    def test_user_recorded_is_default_not_verified(self):
        event = record_ownership_event(self.product, recorded_by=self.user,
                                       event_type=OwnershipEventType.OTHER, event_date=self.today,
                                       new_owner_description="Ada")
        self.assertEqual(event.confirmation_status, "USER_RECORDED")


class CrossAccountTransferTests(TestCase):
    def setUp(self):
        self.sender = User.objects.create_user(email="ada@example.com", password="x" * 12, display_name="Ada")
        self.recipient = User.objects.create_user(email="sam@example.com", password="x" * 12, display_name="Sam")
        self.stranger = User.objects.create_user(email="eve@example.com", password="x" * 12)
        self.product = Product.objects.create(owner=self.sender, name="Camera")
        self.today = timezone.localdate()

    def _pending(self):
        return create_transfer(
            self.product, sender=self.sender, recipient=self.recipient,
            event_type=OwnershipEventType.GIFT, event_date=self.today,
        )

    def test_pending_until_accepted_then_ownership_moves_with_history(self):
        record_ownership_event(self.product, recorded_by=self.sender,
                               event_type=OwnershipEventType.INITIAL_ACQUISITION,
                               event_date=self.today - timedelta(days=90), new_owner_description="Ada")
        event = self._pending()
        self.product.refresh_from_db()
        self.assertEqual(self.product.owner, self.sender)  # unchanged while pending
        self.assertEqual(event.transfer_status, TransferStatus.PENDING)

        accept_transfer(event, self.recipient)
        self.product.refresh_from_db()
        self.assertEqual(self.product.owner, self.recipient)
        self.assertEqual(event.transfer_status, TransferStatus.ACCEPTED)
        self.assertIsNotNone(event.responded_at)
        # Full history travels with the product
        self.assertEqual(len(ownership_timeline(self.product)), 2)

    def test_accepting_transfer_revokes_previous_owners_share_links(self):
        from sharing.models import ShareLink, ShareStatus

        link, _raw = ShareLink.create_for(product=self.product, owner=self.sender, permissions=["identity"])
        accept_transfer(self._pending(), self.recipient)
        link.refresh_from_db()
        self.assertEqual(link.status, ShareStatus.REVOKED)

    def test_transfer_hides_sellers_financials_but_keeps_product_history(self):
        from decimal import Decimal

        from evidence.models import EvidenceAssociation, EvidenceItem
        from purchases.models import Purchase, PurchaseItem
        from servicing.models import ServiceRecord
        from warranties.models import Warranty

        purchase = Purchase.objects.create(owner=self.sender, retailer_name="Shop", total=Decimal("999"))
        PurchaseItem.objects.create(purchase=purchase, product=self.product, description="Camera", unit_price=Decimal("999"))
        ServiceRecord.objects.create(product=self.product, service_date=self.today, cost=Decimal("80"), work_performed="New lens")
        Warranty.objects.create(product=self.product, provider="Canon", end_date=self.today + timedelta(days=200))
        invoice = EvidenceItem.objects.create(owner=self.sender, evidence_type="PURCHASE_INVOICE", raw_text="inv")
        manual = EvidenceItem.objects.create(owner=self.sender, evidence_type="PRODUCT_MANUAL", raw_text="man")
        for ev in (invoice, manual):
            EvidenceAssociation.objects.create(evidence_item=ev, product=self.product)

        accept_transfer(self._pending(), self.recipient)

        self.assertFalse(self.product.purchase_items.exists())          # price/retailer link gone
        self.assertTrue(Purchase.objects.filter(pk=purchase.pk, total=Decimal("999")).exists())  # seller keeps theirs
        service = self.product.service_records.get()
        self.assertIsNone(service.cost)
        self.assertEqual(service.work_performed, "New lens")             # history travels
        self.assertEqual(self.product.warranties.count(), 1)
        self.assertFalse(EvidenceAssociation.objects.filter(evidence_item=invoice, product=self.product).exists())
        # the manual is COPIED to the buyer as a real item they own; the seller keeps their original
        copied = EvidenceAssociation.objects.get(product=self.product, evidence_item__owner=self.recipient).evidence_item
        self.assertEqual(copied.evidence_type, "PRODUCT_MANUAL")
        self.assertTrue(EvidenceItem.objects.filter(pk=manual.pk, owner=self.sender).exists())
        self.assertFalse(EvidenceAssociation.objects.filter(product=self.product, evidence_item__owner=self.sender).exists())

    def test_transferred_document_file_is_readable_by_the_buyer(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from evidence.models import EvidenceAssociation
        from evidence.services import create_evidence

        manual = create_evidence(self.sender, title="Manual", evidence_type="PRODUCT_MANUAL",
                                 uploads=[SimpleUploadedFile("m.txt", b"how to use", content_type="text/plain")])
        EvidenceAssociation.objects.create(evidence_item=manual, product=self.product)
        accept_transfer(self._pending(), self.recipient)
        copy = EvidenceAssociation.objects.get(product=self.product).evidence_item
        self.assertEqual(copy.owner, self.recipient)
        self.client.force_login(self.recipient)
        att = copy.attachments.get()
        response = self.client.get(f"/api/evidence/{copy.pk}/files/{att.pk}/")
        self.assertEqual(b"".join(response.streaming_content), b"how to use")

    def test_only_recipient_can_respond(self):
        from django.core.exceptions import ValidationError

        event = self._pending()
        with self.assertRaises(ValidationError):
            accept_transfer(event, self.stranger)
        with self.assertRaises(ValidationError):
            accept_transfer(event, self.sender)

    def test_reject_and_cancel_leave_ownership_untouched(self):
        event = self._pending()
        reject_transfer(event, self.recipient)
        self.product.refresh_from_db()
        self.assertEqual(self.product.owner, self.sender)
        self.assertEqual(event.transfer_status, TransferStatus.REJECTED)

        second = create_transfer(self.product, sender=self.sender, recipient=self.recipient,
                                 event_type=OwnershipEventType.TRANSFER, event_date=self.today)
        cancel_transfer(second, self.sender)
        self.assertEqual(second.transfer_status, TransferStatus.CANCELLED)
        self.product.refresh_from_db()
        self.assertEqual(self.product.owner, self.sender)

    def test_after_accept_previous_owner_loses_access(self):
        import json

        event = self._pending()
        self.client.force_login(self.recipient)
        response = self.client.post(f"/api/ownership/transfers/{event.pk}/accept/", json.dumps({}),
                                    content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        self.product.refresh_from_db()
        self.assertEqual(self.product.owner, self.recipient)
        # Recipient can open it, sender no longer can
        self.assertEqual(self.client.get(f"/api/products/{self.product.pk}/").status_code, 200)
        self.client.force_login(self.sender)
        self.assertEqual(self.client.get(f"/api/products/{self.product.pk}/").status_code, 404)
