from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render

from audit.services import log_action

from .forms import WarrantyClaimForm, WarrantyForm
from .models import CoverageType, Warranty, WarrantyClaim, WarrantyStatus


def owned_warranty(request, pk):
    return get_object_or_404(Warranty, pk=pk, product__owner=request.user)


def coverage_runway(warranties, limit=8, today=None):
    """Shared-axis timeline rows for live warranties; a missing start date is drawn open-ended, not invented."""
    from django.utils import timezone

    today = today or timezone.localdate()
    live = sorted(
        (w for w in warranties if w.end_date and w.end_date >= today and not w.cancelled),
        key=lambda w: w.end_date,
    )[:limit]
    if not live:
        return None
    first = min([today] + [w.start_date for w in live if w.start_date])
    span = max((max(w.end_date for w in live) - first).days, 1)
    pct = lambda d: round(max(0, min(100, (d - first).days / span * 100)), 2)
    rows = []
    for w in live:
        left = pct(w.start_date) if w.start_date else 0
        rows.append({"w": w, "left": left, "width": round(max(pct(w.end_date) - left, 1.5), 2), "open": not w.start_date})
    return {"rows": rows, "today": pct(today), "first": first, "last": max(w.end_date for w in live)}


@login_required
def warranty_list(request):
    warranties = list(
        Warranty.objects.filter(product__owner=request.user).select_related("product").prefetch_related("claims")
    )
    for w in warranties:
        w.effective_status = w.computed_status()
    status_filter = request.GET.get("status", "")
    if status_filter in WarrantyStatus.values:
        warranties = [w for w in warranties if w.effective_status == status_filter]
    coverage_type = request.GET.get("type", "")
    if coverage_type:
        warranties = [w for w in warranties if w.coverage_type == coverage_type]
    q = request.GET.get("q", "").strip()
    if q:
        warranties = [w for w in warranties if q.lower() in (w.provider or "").lower() or q.lower() in (w.reference_number or "").lower() or q.lower() in w.product.name.lower()]
    paginator = Paginator(warranties, 20)
    page = paginator.get_page(request.GET.get("page"))
    return render(request, "warranties/list.html", {
        "runway": coverage_runway(warranties), "page": page, "q": q, "status": status_filter,
        "statuses": WarrantyStatus.choices, "coverage_types": CoverageType.choices,
    })


@login_required
def warranty_create(request):
    product = None
    if request.GET.get("product"):
        product = get_object_or_404(request.user.products.all(), pk=request.GET["product"])
    if request.method == "POST":
        form = WarrantyForm(request.POST, owner=request.user)
        if form.is_valid():
            warranty = form.save()
            log_action(request.user, "warranty.create", warranty)
            messages.success(request, "Warranty record saved.")
            return redirect("warranties:detail", pk=warranty.pk)
    else:
        form = WarrantyForm(owner=request.user, initial={"product": product.pk} if product else None)
    return render(request, "warranties/form.html", {"form": form, "title": "Add warranty"})


@login_required
def warranty_detail(request, pk):
    warranty = owned_warranty(request, pk)
    warranty.effective_status = warranty.computed_status()
    from evidence.models import EvidenceAssociation

    return render(request, "warranties/detail.html", {
        "warranty": warranty,
        "claims": warranty.claims.all(),
        "remaining_days": warranty.remaining_days(),
        "evidence_links": EvidenceAssociation.objects.filter(warranty=warranty).select_related("evidence_item"),
    })


@login_required
def warranty_edit(request, pk):
    warranty = owned_warranty(request, pk)
    if request.method == "POST":
        form = WarrantyForm(request.POST, owner=request.user, instance=warranty)
        if form.is_valid():
            saved = form.save()
            log_action(request.user, "warranty.update", saved)
            messages.success(request, "Warranty updated.")
            return redirect("warranties:detail", pk=saved.pk)
    else:
        form = WarrantyForm(owner=request.user, instance=warranty)
    return render(request, "warranties/form.html", {"form": form, "title": "Edit warranty", "warranty": warranty})


@login_required
def claim_create(request, pk):
    warranty = owned_warranty(request, pk)
    if request.method == "POST":
        form = WarrantyClaimForm(request.POST)
        if form.is_valid():
            claim = form.save(commit=False)
            claim.warranty = warranty
            claim.product = warranty.product
            claim.clean()
            claim.save()
            log_action(request.user, "warranty.claim_create", claim)
            messages.success(request, "Claim recorded.")
            return redirect("warranties:detail", pk=warranty.pk)
    else:
        form = WarrantyClaimForm()
    return render(request, "warranties/claim_form.html", {"form": form, "warranty": warranty, "title": "Record claim"})


@login_required
def claim_edit(request, pk, claim_pk):
    warranty = owned_warranty(request, pk)
    claim = get_object_or_404(WarrantyClaim, pk=claim_pk, warranty=warranty)
    if request.method == "POST":
        form = WarrantyClaimForm(request.POST, instance=claim)
        if form.is_valid():
            form.save()
            messages.success(request, "Claim updated.")
            return redirect("warranties:detail", pk=warranty.pk)
    else:
        form = WarrantyClaimForm(instance=claim)
    return render(request, "warranties/claim_form.html", {"form": form, "warranty": warranty, "claim": claim, "title": "Edit claim"})
