from collections import Counter

from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.shortcuts import render
from django.utils import timezone


@login_required
def home(request):
    """Dashboard calculated live from the user's own records (DASH-01/02)."""
    from evidence.models import EvidenceItem, ProcessingStatus
    from products.models import Product, ProductStatus
    from servicing.models import ServiceRecord
    from warranties.models import Warranty, WarrantyStatus

    user = request.user
    products = Product.objects.filter(owner=user)
    active_products = products.exclude(current_status=ProductStatus.ARCHIVED)

    by_category = (
        active_products.values("category__name")
        .annotate(count=Count("id"))
        .order_by("-count")
    )
    by_category = [(row["category__name"] or "Uncategorised", row["count"]) for row in by_category]

    warranties = list(Warranty.objects.filter(product__owner=user).select_related("product").prefetch_related("claims"))
    status_counts = Counter()
    expiring = []
    expired_count = 0
    active_count = 0
    for w in warranties:
        w.effective_status = w.computed_status()
        status_counts[w.effective_status] += 1
        if w.effective_status == WarrantyStatus.EXPIRING_SOON:
            expiring.append(w)
        elif w.effective_status == WarrantyStatus.EXPIRED:
            expired_count += 1
        elif w.effective_status == WarrantyStatus.ACTIVE:
            active_count += 1
    expiring.sort(key=lambda w: w.end_date)

    # Filter in SQL so the count covers every product, not just the first page.
    from django.db.models import Exists, OuterRef, Q

    from products.models import ProductIdentifier
    from purchases.models import PurchaseItem

    incomplete = active_products.annotate(
        has_identifier=Exists(ProductIdentifier.objects.filter(product=OuterRef("pk"))),
        has_purchase=Exists(PurchaseItem.objects.filter(product=OuterRef("pk"))),
    ).filter(
        Q(has_identifier=False) | Q(has_purchase=False) | Q(acquisition_date__isnull=True) | Q(category__isnull=True)
    )
    missing_count = incomplete.count()
    missing = [
        (product, product.missing_information())
        for product in incomplete.prefetch_related("identifiers", "purchase_items")[:8]
    ]

    # "Needs attention": the few things worth acting on today.
    from django.urls import reverse

    from ownership.models import OwnershipEvent, TransferStatus

    attention = []
    for w in expiring[:5]:
        days = w.remaining_days()
        attention.append({"level": "warn", "url": reverse("products:claim_kit", args=[w.product_id]),
                          "text": f"{w.product.name}: warranty ends in {days} day{'s' if days != 1 else ''}",
                          "action": "Claim kit"})
    for event in OwnershipEvent.objects.filter(
        transfer_recipient=user, transfer_status=TransferStatus.PENDING
    ).select_related("product"):
        attention.append({"level": "info", "url": reverse("ownership:list"),
                          "text": f"{event.product.name} was offered to you", "action": "Respond"})
    needs_review_count = EvidenceItem.objects.filter(owner=user, processing_status=ProcessingStatus.NEEDS_REVIEW).count()
    if needs_review_count:
        attention.append({"level": "info", "url": reverse("evidence:list") + "?status=NEEDS_REVIEW",
                          "text": f"{needs_review_count} receipt{'s' if needs_review_count != 1 else ''} ready to review",
                          "action": "Review"})
    unprotected = active_products.filter(warranties__isnull=True)
    unprotected_count = unprotected.count()
    if unprotected_count:
        attention.append({"level": "muted", "url": reverse("products:list"),
                          "text": f"{unprotected_count} product{'s' if unprotected_count != 1 else ''} with no warranty recorded",
                          "action": "Fix"})

    live = [w for w in warranties if w.effective_status in (
        WarrantyStatus.ACTIVE, WarrantyStatus.EXPIRING_SOON, WarrantyStatus.CLAIM_SUBMITTED,
        WarrantyStatus.CLAIM_IN_PROGRESS, WarrantyStatus.CLAIM_RESOLVED)]
    live.sort(key=lambda w: w.end_date)

    context = {
        "attention": attention,
        "coverage_soonest": live[:5],
        "covered_count": len(live),
        "total_products": active_products.count(),
        "by_category": by_category,
        "active_warranties": active_count,
        "expiring_warranties": expiring,
        "expired_warranties": expired_count,
        "unknown_warranties": status_counts.get(WarrantyStatus.UNKNOWN, 0),
        "missing_products": missing,
        "missing_count": missing_count,
        "recent_products": active_products.order_by("-created_at")[:6],
        "recent_services": ServiceRecord.objects.filter(product__owner=user).select_related("product")[:6],
        "recent_evidence": EvidenceItem.objects.filter(owner=user)[:6],
        "needs_review_count": needs_review_count,
        "today": timezone.localdate(),
    }
    return render(request, "dashboard/home.html", context)
