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
    """One coverage agreement. Status is never stored: it is derived from the
    dates and claims on every read (WAR-06/07/09), so it can never go stale.
    The only user-set state is ``cancelled``."""

    product = models.ForeignKey("products.Product", on_delete=models.CASCADE, related_name="warranties")
    provider = models.CharField(max_length=200, blank=True)
    coverage_type = models.CharField(max_length=32, choices=CoverageType.choices, default=CoverageType.MANUFACTURER)
    reference_number = models.CharField(max_length=120, blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    terms = models.TextField(blank=True)
    exclusions = models.TextField(blank=True)
    claim_contact = models.CharField(max_length=255, blank=True)
    # Many warranties only reach full coverage if registered with the
    # provider within N days of purchase — track that deadline explicitly.
    registration_deadline = models.DateField(null=True, blank=True)
    registration_url = models.URLField(max_length=500, blank=True)
    registered_at = models.DateField(null=True, blank=True)
    cancelled = models.BooleanField(default=False)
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
        if self.cancelled:
            return WarrantyStatus.CANCELLED
        today = today or timezone.localdate()
        if self.end_date is None:
            return WarrantyStatus.UNKNOWN  # unknown coverage is not expired coverage
        if self.end_date < today:
            return WarrantyStatus.EXPIRED
        # Open claim states outrank the plain ACTIVE label while coverage lives.
        # Uses .all() so a prefetch_related("claims") avoids one query per row.
        claims = sorted(self.claims.all(), key=lambda c: (c.submitted_at, c.pk), reverse=True) if self.pk else []
        if claims:
            latest = claims[0]
            if latest.status == WarrantyClaim.Status.IN_PROGRESS:
                return WarrantyStatus.CLAIM_IN_PROGRESS
            if latest.status == WarrantyClaim.Status.SUBMITTED:
                return WarrantyStatus.CLAIM_SUBMITTED
            if latest.status == WarrantyClaim.Status.RESOLVED:
                return WarrantyStatus.CLAIM_RESOLVED
        if self.start_date and self.start_date > today:
            return WarrantyStatus.NOT_STARTED
        if (self.end_date - today).days <= EXPIRING_SOON_DAYS:
            return WarrantyStatus.EXPIRING_SOON
        return WarrantyStatus.ACTIVE

    def meter(self, today=None):
        """Data for the coverage bar: how much of the term is used up.

        state: ok | warn | bad | info | off | unknown (drives colour AND text,
        never colour alone). percent is the elapsed share of the term.
        """
        today = today or timezone.localdate()
        if self.cancelled:
            return {"state": "off", "percent": 0, "label": "Cancelled"}
        if self.end_date is None:
            return {"state": "unknown", "percent": 100, "label": "End date unknown"}
        days = (self.end_date - today).days
        if days < 0:
            return {"state": "bad", "percent": 100, "label": f"Ended {-days} day{'s' if days != -1 else ''} ago"}
        if self.start_date and self.start_date > today:
            until = (self.start_date - today).days
            return {"state": "info", "percent": 0, "label": f"Starts in {until} day{'s' if until != 1 else ''}"}
        if self.start_date and self.end_date > self.start_date:
            percent = round(100 * (today - self.start_date).days / (self.end_date - self.start_date).days)
        else:
            percent = 100 - min(days, 365) * 100 // 365
        label = "Ends today" if days == 0 else f"{days} day{'s' if days != 1 else ''} left"
        return {"state": "warn" if days <= EXPIRING_SOON_DAYS else "ok", "percent": max(0, min(100, percent)), "label": label}

    @property
    def effective_status_label(self):
        """Human label for the calculated status (for templates/pills)."""
        return WarrantyStatus(self.computed_status()).label

    def remaining_days(self, today=None):
        today = today or timezone.localdate()
        if self.end_date is None:
            return None
        return (self.end_date - today).days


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
    # Next day to chase the provider; drives a reminder while the claim is open.
    follow_up_on = models.DateField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-submitted_at"]

    @property
    def is_open(self):
        return self.status in (self.Status.SUBMITTED, self.Status.IN_PROGRESS)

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


class ClaimUpdate(models.Model):
    """One step in a claim's timeline: a status change and/or a note."""

    claim = models.ForeignKey(WarrantyClaim, on_delete=models.CASCADE, related_name="updates")
    status = models.CharField(max_length=32, choices=WarrantyClaim.Status.choices, blank=True)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
