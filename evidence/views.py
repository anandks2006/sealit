import json

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from audit.services import log_action
from ocr_engine.pipeline import process_evidence_item

from .forms import EvidenceCreateForm, ReviewForm
from .models import (
    AssociationType,
    EvidenceAssociation,
    EvidenceItem,
    EvidenceType,
    ProcessingStatus,
    SourceType,
)
from .services import accept_review, create_evidence


def owned_evidence(request, pk):
    return get_object_or_404(EvidenceItem, pk=pk, owner=request.user)


@login_required
def evidence_list(request):
    items = EvidenceItem.objects.filter(owner=request.user)
    status = request.GET.get("status", "")
    q = request.GET.get("q", "").strip()
    if status in ProcessingStatus.values:
        items = items.filter(processing_status=status)
    if q:
        items = items.filter(
            Q(title__icontains=q) | Q(raw_text__icontains=q) | Q(source_reference__icontains=q)
            | Q(extractions__raw_ocr_text__icontains=q)
        ).distinct()
    paginator = Paginator(items.prefetch_related("attachments"), 20)
    page = paginator.get_page(request.GET.get("page"))
    status_counts = [
        (value, label, EvidenceItem.objects.filter(owner=request.user, processing_status=value).count())
        for value, label in ProcessingStatus.choices
    ]
    return render(request, "evidence/list.html", {
        "page": page, "q": q, "status": status, "status_counts": status_counts,
    })


@login_required
def evidence_create(request):
    if request.method == "POST":
        form = EvidenceCreateForm(request.POST, request.FILES)
        uploads = request.FILES.getlist("files")
        if form.is_valid() and (uploads or (request.POST.get("raw_text") or "").strip()):
            try:
                item = create_evidence(
                    request.user,
                    title=form.cleaned_data["title"],
                    evidence_type=form.cleaned_data["evidence_type"],
                    source_type=form.cleaned_data["source_type"],
                    raw_text=request.POST.get("raw_text", ""),
                    uploads=uploads,
                )
            except ValidationError as exc:
                form.add_error(None, exc.message if hasattr(exc, "message") else "; ".join(exc.messages))
            else:
                log_action(request.user, "evidence.create", item, {"source": item.source_type})
                if item.processing_status == ProcessingStatus.DUPLICATE:
                    messages.warning(request, "This looks like a duplicate import — it was kept aside as Duplicate rather than processed again.")
                elif not uploads:
                    # Pasted text needs no engine: extract candidates immediately.
                    process_evidence_item(item)
                    messages.success(request, "Evidence received. Review the extracted details when ready.")
                elif settings.SEALIT_OCR_ASYNC:
                    messages.success(request, "Evidence received and queued. Details will be extracted in the background — this page refreshes when ready.")
                else:
                    messages.success(request, "Evidence received. Open it and choose “Run OCR” to extract details locally.")
                return redirect("evidence:detail", pk=item.pk)
        if uploads or (request.POST.get("raw_text") or "").strip():
            pass
        else:
            form.add_error(None, "Add at least one file or paste some text.")
    else:
        form = EvidenceCreateForm()
    return render(request, "evidence/create.html", {"form": form})


@login_required
def evidence_camera(request):
    """Camera-first capture page: photograph a receipt in-browser, then
    submit it through the normal Evidence Inbox create flow (OpenCV + OCR
    + human review happen server-side exactly as for uploads)."""
    return render(request, "evidence/camera.html", {})


@login_required
def evidence_detail(request, pk):
    item = owned_evidence(request, pk)
    extraction = item.latest_extraction()
    context = {
        "item": item,
        "attachments": item.attachments.all(),
        "extractions": item.extractions.all()[:5],
        "extraction": extraction,
        "associations": item.associations.select_related("product", "purchase", "warranty", "service_record"),
        "queued_async": settings.SEALIT_OCR_ASYNC,
        "evidence_types": EvidenceType.choices,
        "association_types": AssociationType.choices,
        "quality": (extraction.preprocessing_metadata or {}).get("quality_before") if extraction else None,
    }
    return render(request, "evidence/detail.html", context)


@login_required
@require_POST
def evidence_process(request, pk):
    item = owned_evidence(request, pk)
    engine = request.POST.get("engine") or None
    options = {"threshold": request.POST.get("threshold", "1") == "1"}
    if settings.SEALIT_OCR_ASYNC:
        # Re-queue; the worker picks it up with default engine/options.
        if item.processing_status != ProcessingStatus.RECEIVED:
            try:
                item.transition(ProcessingStatus.RECEIVED)
            except ValidationError as exc:
                messages.error(request, "; ".join(exc.messages))
                return redirect("evidence:detail", pk=item.pk)
        messages.success(request, "Queued for background processing.")
        return redirect("evidence:detail", pk=item.pk)
    process_evidence_item(item, engine_name=engine, preprocess_options=options)
    item.refresh_from_db()
    if item.processing_status == ProcessingStatus.NEEDS_REVIEW:
        messages.success(request, "Processing finished. Review the extracted details.")
    else:
        extraction = item.latest_extraction()
        messages.error(request, f"Processing failed: {(extraction.error_message if extraction else '') or 'see details'}. The original file is preserved — you can retry or enter details manually.")
    return redirect("evidence:review", pk=item.pk)


@login_required
def evidence_review(request, pk):
    item = owned_evidence(request, pk)
    extraction = item.latest_extraction()
    extracted = (extraction.extracted_data if extraction else {}) or {}
    confidence = (extraction.confidence_data if extraction else {}) or {}

    if request.method == "POST":
        action = request.POST.get("action", "accept")
        if action == "reject":
            item.transition(ProcessingStatus.REJECTED)
            log_action(request.user, "evidence.reject", item)
            messages.success(request, "Evidence marked as rejected. The original is kept.")
            return redirect("evidence:detail", pk=item.pk)
        form = ReviewForm(request.POST, owner=request.user)
        if form.is_valid():
            reviewed = {
                "retailer": form.cleaned_data["retailer"],
                "invoice_number": form.cleaned_data["invoice_number"],
                "order_number": form.cleaned_data["order_number"],
                "purchase_date": form.cleaned_data["purchase_date"].isoformat() if form.cleaned_data["purchase_date"] else "",
                "currency": form.cleaned_data["currency"],
                "subtotal": form.cleaned_data["subtotal"],
                "tax": form.cleaned_data["tax"],
                "discount": form.cleaned_data["discount"],
                "delivery_charge": form.cleaned_data["delivery_charge"],
                "total": form.cleaned_data["total"],
                "serial_number": form.cleaned_data["serial_number"],
                "line_items": extracted.get("line_items", []),
            }
            item.evidence_type = form.cleaned_data["evidence_type"]
            item.save(update_fields=["evidence_type", "updated_at"])
            if item.processing_status == ProcessingStatus.FAILED:
                item.transition(ProcessingStatus.NEEDS_REVIEW)
            result = accept_review(
                item, request.user, reviewed=reviewed,
                product=form.cleaned_data["product"],
                purchase=form.cleaned_data["purchase"],
                create_purchase=form.cleaned_data["create_purchase"],
                new_product_name=form.cleaned_data["new_product_name"].strip(),
                warranty_months=form.cleaned_data["warranty_months"],
            )
            log_action(request.user, "evidence.accept", item, {"created_purchase": bool(result["purchase"]), "created_product": bool(result["product"])})
            if result.get("warranty"):
                w = result["warranty"]
                messages.success(request, f"Saved. Warranty until {w.end_date} — we'll remind you before it ends." if w.end_date
                                 else "Saved. Warranty created (add a purchase date to calculate its end).")
            else:
                messages.success(request, "Evidence accepted. Your confirmed details were saved.")
            if result.get("serial_duplicate"):
                messages.warning(request, "Heads up: another of your products already has this serial number. Check the product's identifiers.")
            return redirect("evidence:detail", pk=item.pk)
    else:
        initial = {k: extracted.get(k, "") for k in (
            "retailer", "invoice_number", "order_number", "currency",
            "subtotal", "tax", "discount", "delivery_charge", "total", "serial_number",
        )}
        initial["purchase_date"] = extracted.get("purchase_date") or None
        initial["warranty_months"] = extracted.get("warranty_months")
        # One-confirm capture: default to creating the purchase and a product from the first line item.
        initial["create_purchase"] = True
        lines = extracted.get("line_items") or []
        if lines and isinstance(lines[0], dict):
            initial["new_product_name"] = str(lines[0].get("description", ""))[:200]
        initial["evidence_type"] = item.evidence_type
        form = ReviewForm(initial=initial, owner=request.user)

    return render(request, "evidence/review.html", {
        "item": item, "form": form, "extraction": extraction,
        "extracted": extracted, "confidence": confidence,
        "raw_text": extraction.raw_ocr_text if extraction else item.raw_text,
        "attachments": item.attachments.all(),
    })


@login_required
@require_POST
def evidence_classify(request, pk):
    item = owned_evidence(request, pk)
    new_type = request.POST.get("evidence_type", "")
    if new_type in EvidenceType.values:
        item.evidence_type = new_type
        item.save(update_fields=["evidence_type", "updated_at"])
        messages.success(request, "Evidence classified.")
    return redirect("evidence:detail", pk=item.pk)


@login_required
@require_POST
def evidence_associate(request, pk):
    item = owned_evidence(request, pk)
    target_type = request.POST.get("target_type", "")
    target_id = request.POST.get("target_id", "")
    assoc_type = request.POST.get("association_type", AssociationType.SUPPORTS)
    target_map = {
        "product": (request.user.products, "product"),
        "purchase": (request.user.purchases, "purchase"),
        "warranty": (request.user.products.none(), "warranty"),
        "service_record": (request.user.products.none(), "service_record"),
    }
    if target_type == "warranty":
        from warranties.models import Warranty

        target_map["warranty"] = (Warranty.objects.filter(product__owner=request.user), "warranty")
    if target_type == "service_record":
        from servicing.models import ServiceRecord

        target_map["service_record"] = (ServiceRecord.objects.filter(product__owner=request.user), "service_record")
    if target_type not in target_map or assoc_type not in AssociationType.values:
        messages.error(request, "Choose a valid record to associate.")
        return redirect("evidence:detail", pk=item.pk)
    queryset, field = target_map[target_type]
    target = get_object_or_404(queryset, pk=target_id)
    association = EvidenceAssociation(
        evidence_item=item, association_type=assoc_type, created_by=request.user,
        **{field: target},
    )
    try:
        association.full_clean()
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
    else:
        association.save()
        messages.success(request, "Evidence associated. Removing the link later will not delete the evidence.")
    return redirect("evidence:detail", pk=item.pk)


@login_required
@require_POST
def evidence_unassociate(request, pk, association_pk):
    item = owned_evidence(request, pk)
    get_object_or_404(EvidenceAssociation, pk=association_pk, evidence_item=item)
    EvidenceAssociation.objects.filter(pk=association_pk, evidence_item=item).delete()
    messages.success(request, "Association removed. The evidence itself was kept.")
    return redirect("evidence:detail", pk=item.pk)


@login_required
def evidence_download(request, pk, attachment_pk):
    item = owned_evidence(request, pk)
    attachment = get_object_or_404(item.attachments.all(), pk=attachment_pk)
    inline = request.GET.get("inline") == "1"
    try:
        return FileResponse(
            attachment.original_file.open("rb"),
            as_attachment=not inline,
            filename=attachment.file_name,
            content_type=attachment.content_type or "application/octet-stream",
        )
    except (FileNotFoundError, OSError):
        raise Http404("Evidence file is missing.")


@login_required
def evidence_delete(request, pk):
    item = owned_evidence(request, pk)
    if request.method == "POST":
        for attachment in item.attachments.all():
            try:
                attachment.original_file.delete(save=False)
            except Exception:
                pass
        log_action(request.user, "evidence.delete", item)
        item.delete()
        messages.success(request, "Evidence deleted, including its original files.")
        return redirect("evidence:list")
    return render(request, "evidence/delete.html", {"item": item})
