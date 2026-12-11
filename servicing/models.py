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
