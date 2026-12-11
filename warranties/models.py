from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class CoverageType(models.TextChoices):
    MANUFACTURER = "MANUFACTURER", "Manufacturer warranty"
    SELLER = "SELLER", "Seller warranty"
    EXTENDED = "EXTENDED", "Extended warranty"
    PROTECTION_PLAN = "PROTECTION_PLAN", "Protection plan"
    INSURANCE = "INSURANCE", "Insurance coverage"
    OTHER = "OTHER", "Other"


class WarrantyStatus(models.TextChoices):
    NOT_STARTED = "NOT_STARTED", "Not started"
    ACTIVE = "ACTIVE", "Active"
    EXPIRING_SOON = "EXPIRING_SOON", "Expiring soon"
    EXPIRED = "EXPIRED", "Expired"
    CLAIM_SUBMITTED = "CLAIM_SUBMITTED", "Claim submitted"
    CLAIM_IN_PROGRESS = "CLAIM_IN_PROGRESS", "Claim in progress"
    CLAIM_RESOLVED = "CLAIM_RESOLVED", "Claim resolved"
    CANCELLED = "CANCELLED", "Cancelled"
    UNKNOWN = "UNKNOWN", "Unknown"


EXPIRING_SOON_DAYS = 30


class Warranty(models.Model):
    """One coverage agreement. Status is CALCULATED (WAR-06/07/09), not
    freely editable, so it cannot contradict the dates/claims."""

    product = models.ForeignKey("products.Product", on_delete=models.CASCADE, related_name="warranties")
    provider = models.CharField(max_length=200, blank=True)
    coverage_type = models.CharField(max_length=32, choices=CoverageType.choices, default=CoverageType.MANUFACTURER)
    reference_number = models.CharField(max_length=120, blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    terms = models.TextField(blank=True)
    exclusions = models.TextField(blank=True)
    claim_contact = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=32, choices=WarrantyStatus.choices, default=WarrantyStatus.UNKNOWN, db_index=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["end_date", "-created_at"]

    def __str__(self):
        return f"{self.get_coverage_type_display()} — {self.provider or 'unknown provider'}"

    def clean(self):
        super().clean()
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError({"end_date": "End date must not be before the start date."})

    def computed_status(self, today=None):
        if self.status == WarrantyStatus.CANCELLED:
            return WarrantyStatus.CANCELLED
        today = today or timezone.localdate()
        if self.end_date is None:
            return WarrantyStatus.UNKNOWN  # unknown coverage is not expired coverage
        if self.end_date < today:
            return WarrantyStatus.EXPIRED
        # Open claim states outrank the plain ACTIVE label while coverage lives.
        latest_claim = self.claims.order_by("-submitted_at", "-id").first() if self.pk else None
        if latest_claim is not None:
            if latest_claim.status == WarrantyClaim.Status.IN_PROGRESS:
                return WarrantyStatus.CLAIM_IN_PROGRESS
            if latest_claim.status == WarrantyClaim.Status.SUBMITTED:
                return WarrantyStatus.CLAIM_SUBMITTED
            if latest_claim.status == WarrantyClaim.Status.RESOLVED:
                return WarrantyStatus.CLAIM_RESOLVED
        if self.start_date and self.start_date > today:
            return WarrantyStatus.NOT_STARTED
        if (self.end_date - today).days <= EXPIRING_SOON_DAYS:
            return WarrantyStatus.EXPIRING_SOON
        return WarrantyStatus.ACTIVE

    @property
    def effective_status_label(self):
        """Human label for the calculated status (for templates/pills)."""
        return WarrantyStatus(self.computed_status()).label

    def remaining_days(self, today=None):
        today = today or timezone.localdate()
        if self.end_date is None:
            return None
        return (self.end_date - today).days

    def save(self, *args, **kwargs):
        # Keep the stored status consistent with dates + claims (WAR rules).
        if self.status != WarrantyStatus.CANCELLED:
            self.status = self.computed_status()
        super().save(*args, **kwargs)
        if self.status != WarrantyStatus.CANCELLED:
            # computed_status may depend on claims saved after this row; the
            # stored value above is already the date-derived value.
            pass


class WarrantyClaim(models.Model):
    class Status(models.TextChoices):
        SUBMITTED = "SUBMITTED", "Submitted"
        IN_PROGRESS = "IN_PROGRESS", "In progress"
        RESOLVED = "RESOLVED", "Resolved"
        REJECTED = "REJECTED", "Rejected"

    warranty = models.ForeignKey(Warranty, on_delete=models.CASCADE, related_name="claims")
    product = models.ForeignKey("products.Product", on_delete=models.CASCADE, related_name="warranty_claims")
    claim_reference = models.CharField(max_length=120, blank=True)
    submitted_at = models.DateTimeField(default=timezone.now)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.SUBMITTED)
    resolution = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-submitted_at"]

    def __str__(self):
        return f"Claim {self.claim_reference or self.pk}"

    def clean(self):
        super().clean()
        if self.warranty_id and self.product_id and self.warranty.product_id != self.product_id:
            raise ValidationError({"product": "Claim product must match the warranty's product."})

    def save(self, *args, **kwargs):
        if self.warranty_id and not self.product_id:
            self.product_id = self.warranty.product_id
        super().save(*args, **kwargs)
        # Refresh the parent warranty's stored status after a claim change.
        warranty = self.warranty
        if warranty.status != WarrantyStatus.CANCELLED:
            warranty.status = warranty.computed_status()
            Warranty.objects.filter(pk=warranty.pk).update(status=warranty.status)
