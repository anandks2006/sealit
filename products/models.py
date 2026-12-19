from django.conf import settings
from django.db import models
from django.utils import timezone

from coreutils.storage import private_storage, product_image_upload_to


class AcquisitionType(models.TextChoices):
    PURCHASED_NEW = "PURCHASED_NEW", "Purchased new"
    PURCHASED_SECOND_HAND = "PURCHASED_SECOND_HAND", "Purchased second-hand"
    GIFT = "GIFT", "Received as a gift"
    INHERITED = "INHERITED", "Inherited"
    TRANSFERRED = "TRANSFERRED", "Transferred"
    OTHER = "OTHER", "Other"


class ProductStatus(models.TextChoices):
    ACTIVE = "ACTIVE", "Active"
    ARCHIVED = "ARCHIVED", "Archived"
    TRANSFERRED = "TRANSFERRED", "Transferred"
    DISPOSED = "DISPOSED", "Disposed"


class Product(models.Model):
    """One record per physical item (PRD 4.3). Identical models owned by the
    same user are separate rows. Purchase data lives in purchases, not here."""

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="products"
    )
    category = models.ForeignKey(
        "catalog.ProductCategory",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="products",
    )
    name = models.CharField(max_length=200)
    brand = models.CharField(max_length=120, blank=True)
    model = models.CharField(max_length=120, blank=True)
    manufacturer = models.CharField(max_length=120, blank=True)
    model_number = models.CharField(max_length=120, blank=True)
    location = models.CharField(max_length=120, blank=True, help_text="Where it lives: room, box or shelf")
    lent_to = models.CharField(max_length=120, blank=True, help_text="Person currently borrowing this product, if lent out")
    lent_at = models.DateField(null=True, blank=True)
    lent_return_due = models.DateField(null=True, blank=True)
    manual_url = models.URLField(max_length=500, blank=True)
    support_url = models.URLField(max_length=500, blank=True)
    description = models.TextField(blank=True)
    image = models.FileField(
        upload_to=product_image_upload_to, storage=private_storage, blank=True
    )
    acquisition_type = models.CharField(
        max_length=32, choices=AcquisitionType.choices, default=AcquisitionType.PURCHASED_NEW
    )
    acquisition_date = models.DateField(null=True, blank=True)
    current_status = models.CharField(
        max_length=32, choices=ProductStatus.choices, default=ProductStatus.ACTIVE, db_index=True
    )
    archived_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["owner", "current_status"])]

    def __str__(self):
        label = self.name
        if self.brand:
            label = f"{self.brand} {label}"
        return label

    @property
    def is_lent(self):
        return bool(self.lent_to)

    @property
    def loan_overdue(self):
        return bool(self.lent_return_due and self.lent_return_due < timezone.localdate())

    @property
    def is_archived(self):
        return self.current_status == ProductStatus.ARCHIVED

    def archive(self):
        self.current_status = ProductStatus.ARCHIVED
        self.archived_at = timezone.now()
        self.save(update_fields=["current_status", "archived_at", "updated_at"])

    def restore(self):
        self.current_status = ProductStatus.ACTIVE
        self.archived_at = None
        self.save(update_fields=["current_status", "archived_at", "updated_at"])

    def coverage_warranty(self):
        """The warranty worth showing on a card: latest-ending non-cancelled one.
        Uses .all() so prefetch_related("warranties") avoids a query per product."""
        live = [w for w in self.warranties.all() if not w.cancelled]
        dated = [w for w in live if w.end_date]
        if dated:
            return max(dated, key=lambda w: w.end_date)
        return live[0] if live else None

    def missing_information(self):
        """Fields the dashboard treats as 'important missing information'."""
        missing = []
        # .all() (not .exists()) so prefetch_related() avoids a query per product.
        if not self.identifiers.all():
            missing.append("No identifier (serial/IMEI/barcode)")
        if not self.purchase_items.all():
            missing.append("No linked purchase")
        if not self.acquisition_date:
            missing.append("No acquisition date")
        if not self.category_id:
            missing.append("No category")
        return missing


class IdentifierType(models.TextChoices):
    SERIAL = "SERIAL", "Serial number"
    IMEI = "IMEI", "IMEI"
    BARCODE = "BARCODE", "Barcode"
    QR = "QR", "QR code"
    OTHER = "OTHER", "Other"


class ProductIdentifier(models.Model):
    """Separate from Product so a product may carry many identifiers (PRD 4.3).

    No global uniqueness: serials may be missing, duplicated in source data
    or mistyped. Duplicates within the owner's registry produce a warning in
    the UI rather than a hard error.
    """

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="identifiers")
    identifier_type = models.CharField(max_length=16, choices=IdentifierType.choices, default=IdentifierType.SERIAL)
    identifier_value = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["identifier_type", "identifier_value"]
        indexes = [models.Index(fields=["identifier_value"])]

    def clean(self):
        super().clean()
        self.identifier_value = (self.identifier_value or "").strip()
        if not self.identifier_value:
            from django.core.exceptions import ValidationError

            raise ValidationError({"identifier_value": "Identifier value is required."})

    def __str__(self):
        return f"{self.get_identifier_type_display()}: {self.identifier_value}"


class ProductPhoto(models.Model):
    """Gallery photos beyond the cover image (Product.image stays the main
    photo). Used for serial-plate shots, condition evidence and resale."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="photos")
    image = models.FileField(upload_to=product_image_upload_to, storage=private_storage)
    caption = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return self.caption or f"Photo {self.pk} of {self.product}"


class ProductAttribute(models.Model):
    """One custom-field value on a product, typed per its CategoryField."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="attributes")
    field = models.ForeignKey(
        "catalog.CategoryField", on_delete=models.CASCADE, related_name="attributes"
    )
    value_text = models.CharField(max_length=500, blank=True)
    value_number = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    value_date = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["product", "field"], name="uniq_product_field_value")
        ]

    def __str__(self):
        return f"{self.field.name}={self.display_value}"

    @property
    def display_value(self):
        if self.field.field_type == "NUMBER" and self.value_number is not None:
            return str(self.value_number)
        if self.field.field_type == "DATE" and self.value_date is not None:
            return self.value_date.isoformat()
        return self.value_text

    def set_value(self, raw):
        """Coerce + validate a raw input per the field type. Raises ValueError
        with a user-facing message on mismatch. Clears typed slots first."""
        from decimal import Decimal, InvalidOperation

        from django.core.exceptions import ValidationError as _VE  # noqa: F401

        self.value_text = ""
        self.value_number = None
        self.value_date = None
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            return
        ftype = self.field.field_type
        if ftype == "NUMBER":
            try:
                self.value_number = Decimal(str(raw))
            except InvalidOperation:
                raise ValueError(f"“{self.field.name}” must be a number.")
        elif ftype == "DATE":
            from datetime import datetime

            try:
                self.value_date = datetime.strptime(str(raw)[:10], "%Y-%m-%d").date()
            except ValueError:
                raise ValueError(f"“{self.field.name}” must be a date (YYYY-MM-DD).")
        elif ftype == "SELECT":
            value = str(raw).strip()
            if self.field.options and value not in self.field.options:
                raise ValueError(f"“{self.field.name}” must be one of: {', '.join(self.field.options)}.")
            self.value_text = value[:500]
        else:
            self.value_text = str(raw).strip()[:500]


class ProductEvent(models.Model):
    """Generic lifecycle events that do not belong to purchase/warranty/
    service/ownership models (PRD 5.15)."""

    class EventType(models.TextChoices):
        REGISTERED = "REGISTERED", "Registered"
        ACQUIRED = "ACQUIRED", "Acquired"
        MOVED = "MOVED", "Moved / relocated"
        RETIRED = "RETIRED", "Retired"
        NOTE = "NOTE", "Note"
        OTHER = "OTHER", "Other"

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="events")
    event_type = models.CharField(max_length=32, choices=EventType.choices, default=EventType.NOTE)
    event_date = models.DateField(db_index=True)
    description = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["event_date", "created_at"]

    def __str__(self):
        return f"{self.get_event_type_display()} — {self.event_date}"
