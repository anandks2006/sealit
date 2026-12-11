from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from products.models import ProductStatus

from .models import OwnershipEvent, OwnershipEventType, TransferStatus


def ownership_timeline(product):
    """All events for a product, oldest first (chronologically preserved)."""
    return list(product.ownership_events.all().order_by("event_date", "created_at", "id"))


def current_owner_description(product):
    """Current owner = new owner of the latest valid event (OWN-04).

    Falls back to the account holder's display name when no event names a
    new owner (e.g. a freshly registered product).
    """
    latest = OwnershipEvent.objects.filter(product=product).order_by("-event_date", "-created_at", "-id").first()
    if latest and latest.new_owner_description:
        return latest.new_owner_description
    owner = product.owner
    return (owner.display_name or owner.email) if owner else ""


def record_ownership_event(product, *, recorded_by, **fields):
    event = OwnershipEvent.objects.create(product=product, recorded_by=recorded_by, **fields)
    # Disposal/transfer-out are reflected on the product status; the full
    # history remains untouched either way.
    if event.event_type == OwnershipEventType.DISPOSAL:
        product.current_status = ProductStatus.DISPOSED
        product.save(update_fields=["current_status", "updated_at"])
    return event


def _owner_label(user):
    return (user.display_name or user.email) if user else ""


FINANCIAL_EVIDENCE_TYPES = ("PURCHASE_INVOICE", "ORDER_CONFIRMATION", "PAYMENT_RECEIPT", "SERVICE_INVOICE")


def _detach_seller_financials(product, seller_id, recipient):
    """Product facts travel with the product; the seller's money does not.

    Purchase links, service costs and invoice/receipt evidence stay with the
    seller (their records are untouched). Warranties, identifiers, service
    history, ownership timeline and events travel, and non-financial
    documents (manuals, warranty certificates, photos...) are COPIED to the
    recipient so they can actually open them.
    """
    from django.core.files.base import ContentFile

    from evidence.models import (
        AssociationType, EvidenceAssociation, EvidenceAttachment, EvidenceItem, ProcessingStatus,
    )
    from coreutils.storage import private_storage  # noqa: F401  (storage is the field default)

    product.purchase_items.update(product=None)
    product.service_records.update(cost=None)
    seller_links = EvidenceAssociation.objects.filter(
        product=product, evidence_item__owner_id=seller_id
    ).select_related("evidence_item")
    for link in list(seller_links):
        source = link.evidence_item
        if source.evidence_type in FINANCIAL_EVIDENCE_TYPES:
            continue
        copy = EvidenceItem.objects.create(
            owner=recipient, title=source.title, evidence_type=source.evidence_type,
            source_type=source.source_type, raw_text=source.raw_text,
            processing_status=ProcessingStatus.ACCEPTED,
        )
        for att in source.attachments.all():
            with att.original_file.open("rb") as fh:
                data = fh.read()
            new = EvidenceAttachment(
                evidence_item=copy, file_name=att.file_name, content_type=att.content_type,
                file_size=att.file_size, checksum=att.checksum, scan_status=att.scan_status,
            )
            new.original_file.save(f"evidence/{__import__('uuid').uuid4().hex}{__import__('pathlib').Path(att.file_name).suffix.lower()}", ContentFile(data), save=False)
            new.save()
        EvidenceAssociation.objects.create(
            evidence_item=copy, product=product, association_type=link.association_type, created_by=recipient,
        )
    # The seller keeps their originals, but they no longer hang off a product they don't own.
    seller_links.delete()


@transaction.atomic
def create_transfer(product, *, sender, recipient, event_type, event_date, description=""):
    """Start a cross-account Sealit transfer. The product stays with the
    sender until the recipient accepts (see accept_transfer)."""
    if product.owner_id != sender.pk:
        raise ValidationError("Only the current owner can transfer this product.")
    if recipient.pk == sender.pk:
        raise ValidationError("You cannot transfer a product to yourself.")
    event = OwnershipEvent.objects.create(
        product=product,
        recorded_by=sender,
        event_type=event_type,
        previous_owner_description=_owner_label(sender),
        new_owner_description=_owner_label(recipient),
        event_date=event_date,
        description=description,
        transfer_recipient=recipient,
        transfer_status=TransferStatus.PENDING,
    )
    from notifications.services import notify
    from notifications.models import Notification

    notify(
        recipient,
        Notification.Type.CUSTOM,
        f"Product transfer awaiting your acceptance: {product.name}",
        f"{_owner_label(sender)} wants to transfer “{product.name}” to you in Sealit. "
        "Accept or reject it from Ownership History. Accepting makes you the owner of this product record.",
        related=event,
        dedup_key=f"ownership-transfer:{event.pk}",
    )
    return event


def _respond(event, user, *, action):
    if event.transfer_status != TransferStatus.PENDING:
        raise ValidationError("This transfer is no longer pending.")
    return TransferStatus.ACCEPTED if action == "accept" else TransferStatus.REJECTED


@transaction.atomic
def accept_transfer(event, user):
    """Recipient accepts: product ownership (and its whole history) moves."""
    if event.transfer_recipient_id != user.pk:
        raise ValidationError("Only the intended recipient can accept this transfer.")
    new_status = _respond(event, user, action="accept")
    # Claim the pending transfer atomically so a double-click / race cannot accept twice.
    claimed = type(event).objects.filter(pk=event.pk, transfer_status=TransferStatus.PENDING).update(
        transfer_status=new_status, responded_at=timezone.now()
    )
    if not claimed:
        raise ValidationError("This transfer is no longer pending.")
    event.refresh_from_db()
    product = event.product
    if product.owner_id != event.recorded_by_id:
        raise ValidationError("This product has already changed owner. The transfer is void.")
    product.owner = user
    product.save(update_fields=["owner", "updated_at"])
    _detach_seller_financials(product, event.recorded_by_id, recipient=user)
    # The previous owner's share links / user shares must not keep exposing a
    # product they no longer own.
    from sharing.models import PassportShare, ShareLink, ShareStatus

    now = timezone.now()
    ShareLink.objects.filter(product=product, status=ShareStatus.ACTIVE).update(status=ShareStatus.REVOKED, revoked_at=now)
    PassportShare.objects.filter(product=product, status=ShareStatus.ACTIVE).update(status=ShareStatus.REVOKED, revoked_at=now)
    return event


@transaction.atomic
def reject_transfer(event, user):
    if event.transfer_recipient_id != user.pk:
        raise ValidationError("Only the intended recipient can reject this transfer.")
    _respond(event, user, action="reject")
    event.transfer_status = TransferStatus.REJECTED
    event.responded_at = timezone.now()
    event.save(update_fields=["transfer_status", "responded_at"])
    return event


@transaction.atomic
def cancel_transfer(event, user):
    """Sender cancels a still-pending transfer."""
    if event.transfer_status != TransferStatus.PENDING:
        raise ValidationError("This transfer is no longer pending.")
    if event.recorded_by_id != user.pk:
        raise ValidationError("Only the sender can cancel this transfer.")
    event.transfer_status = TransferStatus.CANCELLED
    event.responded_at = timezone.now()
    event.save(update_fields=["transfer_status", "responded_at"])
    return event
