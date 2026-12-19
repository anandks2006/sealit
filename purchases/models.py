from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


class PurchaseSource(models.TextChoices):
    RETAIL_STORE = "RETAIL_STORE", "Physical retail store"
    MARKETPLACE = "MARKETPLACE", "Online marketplace"
    MANUFACTURER = "MANUFACTURER", "Manufacturer website"
    SECOND_HAND = "SECOND_HAND", "Second-hand seller"
    GIFT = "GIFT", "Gift"
    OTHER = "OTHER", "Other"


class Purchase(models.Model):
    """A transaction. Distinct from products (PRD 4.4 / rule 1)."""

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="purchases"
    )
    retailer_name = models.CharField(max_length=200, blank=True)
    retailer_address = models.TextField(blank=True)
    invoice_number = models.CharField(max_length=120, blank=True, db_index=True)
    order_number = models.CharField(max_length=120, blank=True, db_index=True)
    purchase_date = models.DateField(null=True, blank=True, db_index=True)
    currency = models.CharField(max_length=3, default="USD")
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    tax = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    discount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    delivery_charge = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    total = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    payment_method = models.CharField(max_length=120, blank=True)
    source_type = models.CharField(max_length=32, choices=PurchaseSource.choices, default=PurchaseSource.RETAIL_STORE)
    notes = models.TextField(blank=True)
    # Last day the retailer accepts returns (purchase_date + window); drives a reminder.
    return_by = models.DateField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-purchase_date", "-created_at"]

    def __str__(self):
        bits = [self.retailer_name or "Purchase"]
        if self.invoice_number:
            bits.append(f"#{self.invoice_number}")
        return " ".join(bits)

    def computed_total(self):
        """subtotal + tax + delivery - discount, when the parts are known.

        Item totals and purchase totals are not assumed identical (PUR-08).
        """
        if None in (self.subtotal,):
            return None
        total = self.subtotal or Decimal("0")
        total += self.tax or Decimal("0")
        total += self.delivery_charge or Decimal("0")
        total -= self.discount or Decimal("0")
        return total


class PurchaseItem(models.Model):
    purchase = models.ForeignKey(Purchase, on_delete=models.CASCADE, related_name="items")
    # Nullable while evidence is still under review (PRD 5.6).
    product = models.ForeignKey(
        "products.Product",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="purchase_items",
    )
    description = models.CharField(max_length=255)
    quantity = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])
    unit_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    line_total = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.description} ×{self.quantity}"

    def clean(self):
        super().clean()
        if self.product_id and self.purchase_id:
            if self.product.owner_id != self.purchase.owner_id:
                raise ValidationError({"product": "A purchase item can only link to your own product."})

    def save(self, *args, **kwargs):
        if self.line_total is None and self.unit_price is not None:
            self.line_total = (self.unit_price * self.quantity).quantize(Decimal("0.01"))
        super().save(*args, **kwargs)


class StatementLineStatus(models.TextChoices):
    PENDING = "PENDING", "Needs review"
    SUGGESTED = "SUGGESTED", "Possible match"
    MATCHED = "MATCHED", "Linked to a purchase"
    PROMOTED = "PROMOTED", "Purchase created"
    DISMISSED = "DISMISSED", "Dismissed"
    DUPLICATE = "DUPLICATE", "Duplicate of an earlier import"
    INFLOW = "INFLOW", "Money in (income/refund)"


class StatementImport(models.Model):
    """One imported bank/card statement CSV. Lines are reviewed by a human
    before anything becomes a Purchase (same review-first rule as OCR)."""

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="statement_imports"
    )
    source_name = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.source_name or f"Statement {self.pk}"


class StatementLine(models.Model):
    statement = models.ForeignKey(StatementImport, on_delete=models.CASCADE, related_name="lines")
    line_date = models.DateField(db_index=True)
    description = models.CharField(max_length=500)
    # Signed: negative = money out (a probable purchase), positive = money in.
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    balance = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=16, choices=StatementLineStatus.choices,
                                default=StatementLineStatus.PENDING, db_index=True)
    # Deterministic best-guess existing purchase (amount+date+merchant tokens).
    suggested_purchase = models.ForeignKey(
        Purchase, on_delete=models.SET_NULL, null=True, blank=True, related_name="statement_suggestions"
    )
    match_score = models.PositiveSmallIntegerField(default=0)
    matched_purchase = models.ForeignKey(
        Purchase, on_delete=models.SET_NULL, null=True, blank=True, related_name="statement_lines"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["line_date", "id"]

    def __str__(self):
        return f"{self.line_date} {self.amount} {self.description[:40]}"
