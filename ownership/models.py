from django.conf import settings
from django.db import models


class OwnershipEventType(models.TextChoices):
    INITIAL_ACQUISITION = "INITIAL_ACQUISITION", "Initial acquisition"
    PURCHASE = "PURCHASE", "Purchase"
    GIFT = "GIFT", "Gift"
    INHERITANCE = "INHERITANCE", "Inheritance"
    TRANSFER = "TRANSFER", "Transfer"
    RESALE = "RESALE", "Resale"
    DONATION = "DONATION", "Donation"
    DISPOSAL = "DISPOSAL", "Disposal"
    OTHER = "OTHER", "Other"


class ConfirmationStatus(models.TextChoices):
    # PRD OWN-07: user-entered claims are not independently verified ownership.
    USER_RECORDED = "USER_RECORDED", "Recorded by user (not independently verified)"
    SUPPORTED_BY_EVIDENCE = "SUPPORTED_BY_EVIDENCE", "Supported by attached evidence"
    VERIFIED = "VERIFIED", "Independently verified"


class TransferStatus(models.TextChoices):
    NONE = "NONE", "Not a Sealit transfer"
    PENDING = "PENDING", "Awaiting recipient acceptance"
    ACCEPTED = "ACCEPTED", "Accepted by recipient"
    REJECTED = "REJECTED", "Rejected by recipient"
    CANCELLED = "CANCELLED", "Cancelled by sender"


class OwnershipEvent(models.Model):
    """Chronological, append-only ownership history (OWN-03/05). Recording a
    transfer never erases earlier events.

    Cross-account Sealit transfers (OWN-09 follow-up): when the sender
    transfers the actual Sealit product record to another registered user,
    the event starts PENDING and the product changes owner only when the
    recipient accepts. Rejection/cancellation leaves ownership untouched.
    """

    product = models.ForeignKey("products.Product", on_delete=models.CASCADE, related_name="ownership_events")
    event_type = models.CharField(max_length=32, choices=OwnershipEventType.choices, db_index=True)
    previous_owner_description = models.CharField(max_length=255, blank=True)
    new_owner_description = models.CharField(max_length=255, blank=True)
    event_date = models.DateField(db_index=True)
    description = models.TextField(blank=True)
    confirmation_status = models.CharField(
        max_length=32, choices=ConfirmationStatus.choices, default=ConfirmationStatus.USER_RECORDED
    )
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="recorded_ownership_events"
    )
    # Cross-account transfer state (null recipient = recorded-only event,
    # e.g. previous owner is not a Sealit user — OWN-08).
    transfer_recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="incoming_transfers"
    )
    transfer_status = models.CharField(
        max_length=16, choices=TransferStatus.choices, default=TransferStatus.NONE, db_index=True
    )
    responded_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def is_pending_transfer(self):
        return self.transfer_status == TransferStatus.PENDING

    class Meta:
        ordering = ["event_date", "created_at", "id"]

    def __str__(self):
        return f"{self.get_event_type_display()} — {self.product} ({self.event_date})"
