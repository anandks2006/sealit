from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from coreutils.storage import private_storage, evidence_upload_to


class SourceType(models.TextChoices):
    MANUAL_UPLOAD = "MANUAL_UPLOAD", "Manual upload"
    PASTED_TEXT = "PASTED_TEXT", "Pasted text"
    GMAIL = "GMAIL", "Gmail"
    SMS_PASTE = "SMS_PASTE", "SMS text (pasted)"
    WHATSAPP_EXPORT = "WHATSAPP_EXPORT", "WhatsApp export"
    OTHER = "OTHER", "Other"


class EvidenceType(models.TextChoices):
    PURCHASE_INVOICE = "PURCHASE_INVOICE", "Purchase invoice"
    ORDER_CONFIRMATION = "ORDER_CONFIRMATION", "Order confirmation"
    PAYMENT_RECEIPT = "PAYMENT_RECEIPT", "Payment receipt"
    WARRANTY_CERTIFICATE = "WARRANTY_CERTIFICATE", "Warranty certificate"
    EXTENDED_WARRANTY = "EXTENDED_WARRANTY", "Extended warranty document"
    PRODUCT_MANUAL = "PRODUCT_MANUAL", "Product manual"
    DELIVERY_CONFIRMATION = "DELIVERY_CONFIRMATION", "Delivery confirmation"
    SERVICE_INVOICE = "SERVICE_INVOICE", "Service invoice"
    REPAIR_REPORT = "REPAIR_REPORT", "Repair report"
    OWNERSHIP_TRANSFER = "OWNERSHIP_TRANSFER", "Ownership transfer document"
    PRODUCT_PHOTOGRAPH = "PRODUCT_PHOTOGRAPH", "Product photograph"
    OTHER = "OTHER", "Other"


class ProcessingStatus(models.TextChoices):
    RECEIVED = "RECEIVED", "Received"
    PROCESSING = "PROCESSING", "Processing"
    NEEDS_REVIEW = "NEEDS_REVIEW", "Needs review"
    ACCEPTED = "ACCEPTED", "Accepted"
    REJECTED = "REJECTED", "Rejected"
    DUPLICATE = "DUPLICATE", "Duplicate"
    FAILED = "FAILED", "Processing failed"


# Explicit state machine (PRD 4.5.2): ACCEPTED is only reachable after review.
ALLOWED_TRANSITIONS = {
    ProcessingStatus.RECEIVED: {ProcessingStatus.PROCESSING, ProcessingStatus.DUPLICATE, ProcessingStatus.REJECTED},
    # PROCESSING -> RECEIVED exists solely for stale-job reclaim by the worker.
    ProcessingStatus.PROCESSING: {ProcessingStatus.NEEDS_REVIEW, ProcessingStatus.FAILED, ProcessingStatus.DUPLICATE, ProcessingStatus.RECEIVED},
    ProcessingStatus.NEEDS_REVIEW: {ProcessingStatus.ACCEPTED, ProcessingStatus.REJECTED, ProcessingStatus.PROCESSING, ProcessingStatus.RECEIVED},
    ProcessingStatus.FAILED: {ProcessingStatus.PROCESSING, ProcessingStatus.REJECTED, ProcessingStatus.NEEDS_REVIEW, ProcessingStatus.RECEIVED},
    ProcessingStatus.ACCEPTED: {ProcessingStatus.REJECTED},
    ProcessingStatus.REJECTED: {ProcessingStatus.PROCESSING},
    ProcessingStatus.DUPLICATE: set(),
}


class EvidenceItem(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="evidence_items"
    )
    source_type = models.CharField(max_length=32, choices=SourceType.choices, default=SourceType.MANUAL_UPLOAD)
    source_reference = models.CharField(max_length=255, blank=True, db_index=True)
    evidence_type = models.CharField(max_length=32, choices=EvidenceType.choices, default=EvidenceType.OTHER, db_index=True)
    title = models.CharField(max_length=255, blank=True)
    raw_text = models.TextField(blank=True)
    # SHA-256 of raw_text (maintained in save()) so duplicate detection is an indexed lookup.
    text_hash = models.CharField(max_length=64, blank=True, db_index=True, editable=False)
    processing_status = models.CharField(
        max_length=16, choices=ProcessingStatus.choices, default=ProcessingStatus.RECEIVED, db_index=True
    )
    duplicate_of = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="duplicates"
    )
    received_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["owner", "processing_status"])]

    def __str__(self):
        return self.title or f"Evidence #{self.pk}"

    def save(self, *args, **kwargs):
        import hashlib

        self.text_hash = (
            hashlib.sha256(self.raw_text.encode("utf-8")).hexdigest() if (self.raw_text or "").strip() else ""
        )
        fields = kwargs.get("update_fields")
        if fields is not None and "raw_text" in fields:
            kwargs["update_fields"] = {*fields, "text_hash"}
        super().save(*args, **kwargs)

    def can_transition_to(self, target):
        return target in ALLOWED_TRANSITIONS.get(self.processing_status, set())

    def transition(self, target):
        target = ProcessingStatus(target)
        if target == self.processing_status:
            return
        if not self.can_transition_to(target):
            raise ValidationError(
                f"Evidence cannot move from {self.processing_status} to {target}."
            )
        # Compare-and-swap: only succeeds if nobody moved the item since we
        # read it, so two workers can never both claim the same RECEIVED item.
        now = timezone.now()
        won = EvidenceItem.objects.filter(pk=self.pk, processing_status=self.processing_status).update(
            processing_status=target, updated_at=now
        )
        if not won:
            self.refresh_from_db(fields=["processing_status"])
            raise ValidationError("This evidence was changed by someone else. Reload and try again.")
        self.processing_status = target
        self.updated_at = now

    def latest_extraction(self):
        return self.extractions.order_by("-created_at", "-id").first()

    @property
    def is_image_evidence(self):
        return any(a.is_image for a in self.attachments.all())


class EvidenceAttachment(models.Model):
    evidence_item = models.ForeignKey(EvidenceItem, on_delete=models.CASCADE, related_name="attachments")
    original_file = models.FileField(upload_to=evidence_upload_to, storage=private_storage)
    file_name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100, blank=True)
    file_size = models.PositiveIntegerField(default=0)
    checksum = models.CharField(max_length=64, db_index=True, blank=True)  # SHA-256 hex
    scan_status = models.CharField(max_length=16, default="SKIPPED", db_index=True)  # SKIPPED/CLEAN/INFECTED/UNAVAILABLE
    scanned_at = models.DateTimeField(null=True, blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return self.file_name

    @property
    def is_image(self):
        name = (self.file_name or "").lower()
        return name.endswith((".jpg", ".jpeg", ".png", ".webp"))


class EvidenceExtraction(models.Model):
    """OCR output, kept strictly separate from confirmed records (PRD 5.9)."""

    class Status(models.TextChoices):
        SUCCESS = "SUCCESS", "Success"
        PARTIAL = "PARTIAL", "Partial extraction"
        FAILED = "FAILED", "Failed"

    evidence_item = models.ForeignKey(EvidenceItem, on_delete=models.CASCADE, related_name="extractions")
    extraction_engine = models.CharField(max_length=64)
    engine_version = models.CharField(max_length=64, blank=True)
    extraction_status = models.CharField(max_length=16, choices=Status.choices, default=Status.SUCCESS)
    raw_ocr_text = models.TextField(blank=True)
    extracted_data = models.JSONField(default=dict, blank=True)
    confidence_data = models.JSONField(default=dict, blank=True)
    preprocessing_metadata = models.JSONField(default=dict, blank=True)
    error_message = models.TextField(blank=True)
    # Set only when a human confirms values in review (PRD 4.6.5/4.6.6).
    confirmed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.extraction_engine} @ {self.created_at:%Y-%m-%d %H:%M}"


class AssociationType(models.TextChoices):
    SUPPORTS = "SUPPORTS", "Supports"
    INVOICE_FOR = "INVOICE_FOR", "Invoice for"
    WARRANTY_FOR = "WARRANTY_FOR", "Warranty document for"
    SERVICE_DOCUMENT_FOR = "SERVICE_DOCUMENT_FOR", "Service document for"
    OWNERSHIP_EVIDENCE_FOR = "OWNERSHIP_EVIDENCE_FOR", "Ownership evidence for"
    OTHER = "OTHER", "Other"


class EvidenceAssociation(models.Model):
    """Explicit links (chosen over generic content-types for DB-level
    integrity, PRD 5.10). Exactly one target, always same-owner."""

    evidence_item = models.ForeignKey(EvidenceItem, on_delete=models.CASCADE, related_name="associations")
    product = models.ForeignKey("products.Product", on_delete=models.CASCADE, null=True, blank=True, related_name="evidence_links")
    purchase = models.ForeignKey("purchases.Purchase", on_delete=models.CASCADE, null=True, blank=True, related_name="evidence_links")
    warranty = models.ForeignKey("warranties.Warranty", on_delete=models.CASCADE, null=True, blank=True, related_name="evidence_links")
    service_record = models.ForeignKey("servicing.ServiceRecord", on_delete=models.CASCADE, null=True, blank=True, related_name="evidence_links")
    association_type = models.CharField(max_length=32, choices=AssociationType.choices, default=AssociationType.SUPPORTS)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="evidence_associations"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["evidence_item", "product", "association_type"],
                condition=models.Q(product__isnull=False),
                name="uniq_assoc_product",
            ),
            models.UniqueConstraint(
                fields=["evidence_item", "purchase", "association_type"],
                condition=models.Q(purchase__isnull=False),
                name="uniq_assoc_purchase",
            ),
            models.UniqueConstraint(
                fields=["evidence_item", "warranty", "association_type"],
                condition=models.Q(warranty__isnull=False),
                name="uniq_assoc_warranty",
            ),
            models.UniqueConstraint(
                fields=["evidence_item", "service_record", "association_type"],
                condition=models.Q(service_record__isnull=False),
                name="uniq_assoc_service",
            ),
        ]

    def __str__(self):
        return f"Evidence #{self.evidence_item_id} → {self.target_label}"

    @property
    def target_label(self):
        target = self.target
        return f"{target.__class__.__name__} #{target.pk}" if target else "(none)"

    @property
    def target(self):
        for field in ("product", "purchase", "warranty", "service_record"):
            obj = getattr(self, field, None)
            if obj is not None:
                return obj
        return None

    def clean(self):
        super().clean()
        targets = [f for f in ("product", "purchase", "warranty", "service_record") if getattr(self, f + "_id", None)]
        if len(targets) != 1:
            raise ValidationError("An association must point to exactly one record.")
        target = self.target
        target_owner = None
        if self.product_id:
            target_owner = target.owner_id
        elif self.purchase_id:
            target_owner = target.owner_id
        elif self.warranty_id:
            target_owner = target.product.owner_id
        elif self.service_record_id:
            target_owner = target.product.owner_id
        if target_owner is not None and self.evidence_item_id and target_owner != self.evidence_item.owner_id:
            raise ValidationError("Evidence cannot be associated with another user's record.")
