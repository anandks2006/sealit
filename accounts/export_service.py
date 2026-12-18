"""User data export: JSON records + original files in a ZIP with a manifest
that preserves cross-record relationships (PRD 9.2)."""
import io
import json
import zipfile
from pathlib import Path

from django.core import serializers
from django.http import HttpResponse
from django.utils import timezone


def _serialize(queryset):
    return json.loads(serializers.serialize("json", queryset))


def build_export_zip(user):
    from catalog.models import ProductCategory
    from evidence.models import EvidenceItem
    from ownership.models import OwnershipEvent
    from notifications.models import Notification
    from products.models import Product, ProductEvent, ProductIdentifier
    from purchases.models import Purchase, PurchaseItem
    from servicing.models import ServiceRecord
    from sharing.models import PassportShare, ShareLink
    from warranties.models import Warranty, WarrantyClaim

    products = Product.objects.filter(owner=user)
    purchases = Purchase.objects.filter(owner=user)
    purchase_items = PurchaseItem.objects.filter(purchase__owner=user)
    evidence = EvidenceItem.objects.filter(owner=user)
    warranties = Warranty.objects.filter(product__owner=user)
    claims = WarrantyClaim.objects.filter(product__owner=user)
    services = ServiceRecord.objects.filter(product__owner=user)
    ownership = OwnershipEvent.objects.filter(product__owner=user)

    data = {
        "exported_at": timezone.now().isoformat(),
        "user": {"email": user.email, "display_name": user.display_name},
        "categories": _serialize(ProductCategory.objects.all()),
        "products": _serialize(products),
        "purchases": _serialize(purchases),
        "purchase_items": _serialize(purchase_items),
        "warranties": _serialize(warranties),
        "warranty_claims": _serialize(claims),
        "service_records": _serialize(services),
        "ownership_events": _serialize(ownership),
        "evidence": _serialize(evidence),
        "evidence_extractions": _serialize(
            __import__("evidence.models", fromlist=["EvidenceExtraction"]).EvidenceExtraction.objects.filter(evidence_item__owner=user)
        ),
        "product_identifiers": _serialize(ProductIdentifier.objects.filter(product__owner=user)),
        "product_events": _serialize(ProductEvent.objects.filter(product__owner=user)),
        "notifications": _serialize(Notification.objects.filter(user=user)),
        "passport_shares": _serialize(PassportShare.objects.filter(owner=user)),
        # token hashes and password hashes are deliberately left out
        "share_links": json.loads(serializers.serialize(
            "json", ShareLink.objects.filter(owner=user), fields=("product", "permissions", "document_ids", "expires_at", "max_views", "view_count", "status", "created_at", "revoked_at"))),
        "evidence_associations": _serialize(
            __import__("evidence.models", fromlist=["EvidenceAssociation"]).EvidenceAssociation.objects.filter(evidence_item__owner=user)
        ),
    }

    buffer = io.BytesIO()
    files_written = 0
    missing_files = []
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("data.json", json.dumps(data, indent=2))
        for product in products:
            if product.image:
                try:
                    arcname = f"product-images/product-{product.pk}{Path(product.image.name).suffix.lower()}"
                    with product.image.open("rb") as fh:
                        archive.writestr(arcname, fh.read())
                    files_written += 1
                except Exception:
                    missing_files.append(product.image.name)
        for item in evidence:
            for attachment in item.attachments.all():
                try:
                    arcname = f"evidence/item-{item.pk}-{Path(attachment.file_name).name}"
                    with attachment.original_file.open("rb") as fh:
                        archive.writestr(arcname, fh.read())
                    files_written += 1
                except Exception:
                    missing_files.append(attachment.file_name)
        manifest = {
            "exported_at": data["exported_at"],
            "counts": {
                "products": products.count(),
                "purchases": purchases.count(),
                "evidence_items": evidence.count(),
                "files": files_written,
            },
            "missing_files": missing_files,
            "notes": "Record PKs in data.json cross-reference purchases, products, evidence, warranties, services and ownership events. Files keep their evidence-item prefix.",
        }
        archive.writestr("manifest.json", json.dumps(manifest, indent=2))
    buffer.seek(0)
    response = HttpResponse(buffer.read(), content_type="application/zip")
    response["Content-Disposition"] = 'attachment; filename="sealit-export.zip"'
    return response
