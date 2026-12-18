from django.db import models


class ServiceType(models.TextChoices):
    MAINTENANCE = "MAINTENANCE", "Routine maintenance"
    INSPECTION = "INSPECTION", "Inspection"
    REPAIR = "REPAIR", "Repair"
    REPLACEMENT = "REPLACEMENT", "Replacement"
    CLEANING = "CLEANING", "Cleaning"
    SOFTWARE = "SOFTWARE", "Software or firmware service"
    WARRANTY_REPAIR = "WARRANTY_REPAIR", "Warranty repair"
    OTHER = "OTHER", "Other"


class ServiceRecord(models.Model):
    product = models.ForeignKey("products.Product", on_delete=models.CASCADE, related_name="service_records")
    service_type = models.CharField(max_length=32, choices=ServiceType.choices, default=ServiceType.REPAIR)
    service_date = models.DateField(db_index=True)
    provider = models.CharField(max_length=200, blank=True)
    service_centre = models.CharField(max_length=200, blank=True)
    problem_description = models.TextField(blank=True)
    diagnosis = models.TextField(blank=True)
    work_performed = models.TextField(blank=True)
    parts_replaced = models.TextField(blank=True)
    cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, default="USD")
    warranty_claim = models.ForeignKey(
        "warranties.WarrantyClaim",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="service_records",
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-service_date", "-created_at"]

    def __str__(self):
        return f"{self.get_service_type_display()} — {self.product} ({self.service_date})"

    def clean(self):
        super().clean()
        from django.core.exceptions import ValidationError

        if self.warranty_claim_id and self.warranty_claim.product.owner_id != self.product.owner_id:
            raise ValidationError({"warranty_claim": "Claim belongs to another user's records."})
        if self.warranty_claim_id and self.warranty_claim.product_id != self.product_id:
            raise ValidationError({"warranty_claim": "Claim is for a different product."})


class MaintenanceTask(models.Model):
    """A recurring chore (descale, change filter, annual service). Marking it
    done logs a MAINTENANCE service record and moves next_due forward."""

    product = models.ForeignKey("products.Product", on_delete=models.CASCADE, related_name="maintenance_tasks")
    title = models.CharField(max_length=200)
    interval_days = models.PositiveIntegerField()
    next_due = models.DateField(db_index=True)
    last_done = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["next_due"]

    def __str__(self):
        return f"{self.title} — {self.product}"

    def mark_done(self, on=None):
        """Log the work and schedule the next one from the day it was actually done."""
        from datetime import timedelta

        from django.utils import timezone

        on = on or timezone.localdate()
        ServiceRecord.objects.create(
            product=self.product, service_type=ServiceType.MAINTENANCE, service_date=on, work_performed=self.title)
        self.last_done, self.next_due = on, on + timedelta(days=self.interval_days)
        self.save(update_fields=["last_done", "next_due"])
