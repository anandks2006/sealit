"""Evidence intake services: validation, duplicates, review acceptance."""
import hashlib
import uuid
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction

from .models import (
    AssociationType,
    EvidenceAssociation,
    EvidenceAttachment,
    EvidenceItem,
    ProcessingStatus,
)

MAGIC_PREFIXES = [
    (b"%PDF", ".pdf"),
    (b"\xff\xd8\xff", ".jpg"),
    (b"\x89PNG\r\n\x1a\n", ".png"),
]


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def detect_type(data: bytes, filename: str):
    ext = Path(filename).suffix.lower()
    for prefix, expected in MAGIC_PREFIXES:
        if data[: len(prefix)] == prefix:
            return expected
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if ext == ".txt":
        try:
            data[:4096].decode("utf-8")
            return ".txt"
        except UnicodeDecodeError:
            return None
    # Binary extension (pdf/jpg/png/webp) without matching magic bytes:
    # treat as undetectable so the extension/content check rejects spoofs.
    return None


def validate_upload(uploaded):
    """Returns (clean_bytes, extension). Raises ValidationError on problems."""
    filename = uploaded.name or ""
    ext = Path(filename).suffix.lower()
    allowed = getattr(settings, "SEALIT_ALLOWED_EXTENSIONS", [".pdf", ".jpg", ".jpeg", ".png", ".webp", ".txt"])
    if ext not in allowed:
        raise ValidationError(f"File type '{ext or '(none)'}' is not supported. Allowed: {', '.join(allowed)}.")
    max_bytes = getattr(settings, "SEALIT_MAX_UPLOAD_BYTES", 10 * 1024 * 1024)
    if uploaded.size and uploaded.size > max_bytes:
        raise ValidationError(f"'{filename}' is larger than the {max_bytes // (1024 * 1024)} MB limit.")
    data = uploaded.read()
    uploaded.seek(0)
    detected = detect_type(data, filename)
    if detected is None:
        raise ValidationError(f"'{filename}' does not look like a valid document or image.")
    # Extension/content mismatch guard (spoofed receipts): jpg/jpeg interchangeable.
    family = {".jpg": ".jpg", ".jpeg": ".jpg"}
    if family.get(ext, ext) != family.get(detected, detected):
        raise ValidationError(f"'{filename}' content does not match its file extension.")
    return data, ext


def find_duplicate(owner, checksum=None, text_hash=None):
    if checksum:
        match = EvidenceAttachment.objects.filter(
            checksum=checksum, evidence_item__owner=owner
        ).select_related("evidence_item").first()
        if match:
            return match.evidence_item
    if text_hash:
        return EvidenceItem.objects.filter(owner=owner, text_hash=text_hash).order_by("id").first()
    return None


@transaction.atomic
def create_evidence(owner, *, title="", evidence_type="OTHER", source_type="MANUAL_UPLOAD",
                    raw_text="", uploads=(), source_reference=""):
    """Intake one evidence item (PRD 4.5.2 steps 1-4). Caller runs OCR after."""
    uploads = list(uploads or ())
    if not uploads and not (raw_text or "").strip():
        raise ValidationError("Provide at least one file or some pasted text.")

    from .scanner import scan_bytes

    prepared = []
    for uploaded in uploads:
        data, ext = validate_upload(uploaded)
        scan_status, scan_detail = scan_bytes(data, uploaded.name)
        if scan_status == "INFECTED":
            raise ValidationError(
                f"'{uploaded.name}' was flagged by the malware scanner and was not imported. ({scan_detail})"
            )
        prepared.append((uploaded, data, ext, scan_status))

    text_hash = sha256_hex(raw_text.encode("utf-8")) if (raw_text or "").strip() else None
    duplicate_of = find_duplicate(owner, text_hash=text_hash)
    for uploaded, data, ext, _scan in prepared:
        duplicate_of = duplicate_of or find_duplicate(owner, checksum=sha256_hex(data))
        if duplicate_of:
            break

    item = EvidenceItem.objects.create(
        owner=owner,
        title=title or (prepared[0][0].name if prepared else "Pasted evidence"),
        evidence_type=evidence_type,
        source_type=source_type,
        source_reference=source_reference,
        raw_text=raw_text or "",
        processing_status=ProcessingStatus.DUPLICATE if duplicate_of else ProcessingStatus.RECEIVED,
        duplicate_of=duplicate_of,
    )
    from django.utils import timezone

    for uploaded, data, ext, scan_status in prepared:
        name = f"evidence/{uuid.uuid4().hex}{ext}"
        attachment = EvidenceAttachment(
            evidence_item=item,
            file_name=Path(uploaded.name).name,
            content_type=getattr(uploaded, "content_type", "") or "",
            file_size=len(data),
            checksum=sha256_hex(data),
            scan_status=scan_status,
            scanned_at=timezone.now() if scan_status != "SKIPPED" else None,
        )
        from django.core.files.base import ContentFile

        attachment.original_file.save(name, ContentFile(data), save=False)
        attachment.save()
    return item


def decimal_or_none(value):
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def add_months(day, months):
    """Calendar-aware month addition (Jan 31 + 1 month = Feb 28/29)."""
    import calendar

    index = day.month - 1 + months
    year, month = day.year + index // 12, index % 12 + 1
    return day.replace(year=year, month=month, day=min(day.day, calendar.monthrange(year, month)[1]))


@transaction.atomic
def accept_review(item, user, *, reviewed, product=None, purchase=None,
                  create_purchase=False, new_product_name="", warranty_months=None):
    """Confirm reviewed values and optionally create purchase/product records.

    OCR output alone never becomes a confirmed record: everything passed
    here was seen and edited by the user in the review form (PRD 4.6.6).
    """
    from purchases.models import Purchase, PurchaseItem
    from products.models import Product

    extraction = item.latest_extraction()
    if extraction:
        extraction.extracted_data = reviewed
        from django.utils import timezone

        extraction.confirmed_at = timezone.now()
        extraction.save(update_fields=["extracted_data", "confirmed_at"])

    created_purchase = None
    if create_purchase:
        created_purchase = Purchase.objects.create(
            owner=user,
            retailer_name=reviewed.get("retailer", "") or "",
            invoice_number=reviewed.get("invoice_number", "") or "",
            order_number=reviewed.get("order_number", "") or "",
            purchase_date=reviewed.get("purchase_date") or None,
            currency=reviewed.get("currency") or user.preferred_currency or "USD",
            tax=decimal_or_none(reviewed.get("tax")),
            discount=decimal_or_none(reviewed.get("discount")),
            delivery_charge=decimal_or_none(reviewed.get("delivery_charge")),
            total=decimal_or_none(reviewed.get("total")),
            subtotal=decimal_or_none(reviewed.get("subtotal")),
            notes=f"Created from reviewed evidence #{item.pk}.",
        )
        days = reviewed.get("return_days")
        created_purchase.refresh_from_db()  # purchase_date may still be the raw string
        if days and created_purchase.purchase_date:
            created_purchase.return_by = created_purchase.purchase_date + timedelta(days=int(days))
            created_purchase.save(update_fields=["return_by"])
        line_items = reviewed.get("line_items") or []
        if isinstance(line_items, str):
            line_items = [{"description": line_items, "quantity": 1, "unit_price": None}]
        for line in line_items:
            if not isinstance(line, dict) or not line.get("description"):
                continue
            PurchaseItem.objects.create(
                purchase=created_purchase,
                description=str(line["description"])[:255],
                quantity=int(line.get("quantity") or 1),
                unit_price=decimal_or_none(line.get("unit_price")),
            )
        purchase = created_purchase

    created_product = None
    if new_product_name:
        created_product = Product.objects.create(
            owner=user,
            name=new_product_name,
            acquisition_date=created_purchase.purchase_date if created_purchase else None,
        )
        if created_purchase:
            items = list(created_purchase.items.all())
            target_item = next((i for i in items if not i.product_id), None)
            if target_item:
                target_item.product = created_product
                target_item.save(update_fields=["product"])
        product = created_product

    if product is not None:
        EvidenceAssociation.objects.get_or_create(
            evidence_item=item, product=product,
            defaults={"association_type": AssociationType.INVOICE_FOR, "created_by": user},
        )
    if purchase is not None:
        EvidenceAssociation.objects.get_or_create(
            evidence_item=item, purchase=purchase,
            defaults={"association_type": AssociationType.INVOICE_FOR, "created_by": user},
        )

    # Register scanned identifiers on the product (serial from the review form,
    # barcode from the QR/barcode reader); warn if another product already has one.
    serial_duplicate = False
    if product is not None:
        from products.models import IdentifierType, ProductIdentifier
        from products.services import duplicate_identifier_warning

        for kind, key in ((IdentifierType.SERIAL, "serial_number"), (IdentifierType.BARCODE, "barcode"),
                          (IdentifierType.QR, "qr_code"), (IdentifierType.IMEI, "imei")):
            value = (reviewed.get(key) or "").strip()
            if not value:
                continue
            if duplicate_identifier_warning(user, kind, value, exclude_product=product) and kind == IdentifierType.SERIAL:
                serial_duplicate = True
            ProductIdentifier.objects.get_or_create(
                product=product, identifier_type=kind, identifier_value__iexact=value,
                defaults={"identifier_value": value[:255]},
            )

    created_warranty = None
    if product is not None and warranty_months:
        from datetime import date

        from warranties.models import Warranty

        start = reviewed.get("purchase_date") or (created_purchase.purchase_date if created_purchase else None)
        if isinstance(start, str):
            start = date.fromisoformat(start)
        created_warranty = Warranty.objects.create(
            product=product,
            provider=(reviewed.get("retailer") or "")[:200],
            start_date=start,
            end_date=add_months(start, int(warranty_months)) if start else None,
            notes=f"{warranty_months}-month warranty read from receipt #{item.pk}; confirmed by you at review.",
        )
        EvidenceAssociation.objects.get_or_create(
            evidence_item=item, warranty=created_warranty,
            defaults={"association_type": AssociationType.WARRANTY_FOR, "created_by": user},
        )

    item.transition(ProcessingStatus.ACCEPTED)
    return {"purchase": created_purchase, "product": created_product,
            "warranty": created_warranty, "serial_duplicate": serial_duplicate}
