"""Passport assembly: a presentation layer over existing records (PRD 4.10).

Nothing here duplicates product/purchase/warranty/service/ownership rows.
"""
from django.utils import timezone


def build_passport_context(product):
    from evidence.models import EvidenceAssociation
    from ownership.services import current_owner_description, ownership_timeline
    from servicing.models import ServiceRecord
    from warranties.models import Warranty

    purchase_items = list(product.purchase_items.select_related("purchase"))
    purchases = []
    seen = set()
    for item in purchase_items:
        if item.purchase_id and item.purchase_id not in seen:
            seen.add(item.purchase_id)
            purchases.append(item.purchase)

    warranties = list(Warranty.objects.filter(product=product))
    for w in warranties:
        w.effective_status = w.computed_status()

    return {
        "product": product,
        "identifiers": list(product.identifiers.all()),
        "purchase_items": purchase_items,
        "purchases": purchases,
        "warranties": warranties,
        "services": list(ServiceRecord.objects.filter(product=product)),
        "ownership_events": ownership_timeline(product),
        "current_owner": current_owner_description(product),
        "events": list(product.events.all()),
        "evidence_links": list(
            EvidenceAssociation.objects.filter(product=product)
            .select_related("evidence_item")
            .prefetch_related("evidence_item__attachments")
        ),
        "generated_at": timezone.localdate(),
    }
