"""Small JSON API for the React app. Session auth + CSRF (same origin); every
query is scoped to request.user, same as the server-rendered views."""
import json
from functools import wraps
from pathlib import Path

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.core.cache import cache
from django.db.models import Count, Q
from django.http import FileResponse, Http404, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from products.models import Product, ProductStatus
from warranties.models import Warranty, WarrantyStatus

MAX_FAILED, LOCKOUT = 5, 15 * 60


def api(view):
    @wraps(view)
    def inner(request, *a, **kw):
        if not request.user.is_authenticated:
            return JsonResponse({"error": "auth"}, status=401)
        return view(request, *a, **kw)

    return inner


def body(request):
    try:
        data = json.loads(request.body or b"{}")
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def user_json(u):
    return {"email": u.email, "name": u.display_name or u.email.split("@")[0]}


def warranty_json(w, today):
    m = w.meter(today)
    return {
        "id": w.pk, "product_id": w.product_id, "product": w.product.name,
        "provider": w.provider or w.get_coverage_type_display(),
        "status": w.computed_status(today), "status_label": w.effective_status_label,
        "end_date": w.end_date, "days": w.remaining_days(today),
        "meter": m,
    }


def product_json(p):
    w = p.coverage_warranty()
    return {
        "id": p.pk, "name": p.name, "brand": p.brand, "model": p.model,
        "category": p.category.name if p.category_id else None,
        "status": p.current_status,
        "warranty": warranty_json(w, timezone.localdate()) if w else None,
    }


@ensure_csrf_cookie
@require_GET
def session(request):
    u = request.user
    return JsonResponse({"user": user_json(u) if u.is_authenticated else None})


@require_POST
def login_view(request):
    d = body(request)
    email = str(d.get("email", "")).strip().lower()
    key = f"login-fail:{request.META.get('REMOTE_ADDR', 'unknown')}:{email}"
    if cache.get(key, 0) >= MAX_FAILED:
        return JsonResponse({"error": "Too many failed attempts. Try again in 15 minutes."}, status=429)
    user = authenticate(request, username=email, password=str(d.get("password", "")))
    if not user:
        cache.set(key, cache.get(key, 0) + 1, LOCKOUT)
        return JsonResponse({"error": "Wrong email or password."}, status=400)
    cache.delete(key)
    login(request, user)
    return JsonResponse({"user": user_json(user)})


@require_POST
def logout_view(request):
    logout(request)
    return JsonResponse({"ok": True})


@api
@require_GET
def today(request):
    from evidence.models import EvidenceItem, ProcessingStatus

    today = timezone.localdate()
    products = Product.objects.filter(owner=request.user).exclude(current_status=ProductStatus.ARCHIVED)
    ws = list(Warranty.objects.filter(product__owner=request.user).select_related("product").prefetch_related("claims"))
    live = {WarrantyStatus.ACTIVE, WarrantyStatus.EXPIRING_SOON, WarrantyStatus.CLAIM_SUBMITTED,
            WarrantyStatus.CLAIM_IN_PROGRESS, WarrantyStatus.CLAIM_RESOLVED}
    live_ws = sorted((w for w in ws if w.computed_status(today) in live), key=lambda w: w.end_date)
    expiring = [w for w in live_ws if w.computed_status(today) == WarrantyStatus.EXPIRING_SOON]
    return JsonResponse({
        "date": today,
        "counts": {
            "products": products.count(), "covered": len(live_ws), "expiring": len(expiring),
            "review": EvidenceItem.objects.filter(owner=request.user, processing_status=ProcessingStatus.NEEDS_REVIEW).count(),
        },
        "soonest": [warranty_json(w, today) for w in live_ws[:5]],
        "recent": [product_json(p) for p in products.select_related("category").prefetch_related("warranties").order_by("-created_at")[:4]],
    })


@api
def products(request):
    if request.method == "POST":
        d = body(request)
        name = str(d.get("name", "")).strip()[:200]
        if not name:
            return JsonResponse({"error": "Name is required."}, status=400)
        p = Product.objects.create(owner=request.user, name=name, brand=str(d.get("brand", "")).strip()[:120],
                                   model=str(d.get("model", "")).strip()[:120])
        return JsonResponse(product_json(p), status=201)
    q = request.GET.get("q", "").strip()
    qs = Product.objects.filter(owner=request.user).exclude(current_status=ProductStatus.ARCHIVED)
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(brand__icontains=q) | Q(model__icontains=q))
    qs = qs.select_related("category").prefetch_related("warranties")[:200]
    return JsonResponse({"results": [product_json(p) for p in qs]})


@api
@require_GET
def product_detail(request, pk):
    try:
        p = Product.objects.select_related("category").prefetch_related("warranties", "identifiers").get(pk=pk, owner=request.user)
    except Product.DoesNotExist:
        return JsonResponse({"error": "Not found"}, status=404)
    today = timezone.localdate()
    out = product_json(p)
    out.update({
        "acquired": p.acquisition_date, "description": p.description,
        "identifiers": [{"type": i.get_identifier_type_display(), "value": i.identifier_value} for i in p.identifiers.all()],
        "warranties": [warranty_json(w, today) for w in p.warranties.all() if not w.cancelled],
        "missing": p.missing_information(),
    })
    return JsonResponse(out)


@api
@require_GET
def warranties(request):
    today = timezone.localdate()
    ws = Warranty.objects.filter(product__owner=request.user).select_related("product").prefetch_related("claims")
    return JsonResponse({"results": [warranty_json(w, today) for w in ws]})


def spa(request, path=""):
    """Serve the built React app (index.html for any client-side route)."""
    root = Path(settings.BASE_DIR) / "static" / "app"
    f = root / "index.html"
    if not f.exists():
        raise Http404("React build missing: run `npm run build` in web/.")
    r = FileResponse(open(f, "rb"), content_type="text/html")
    r["Cache-Control"] = "no-cache"
    return r


# ---------------------------------------------------------------- evidence --

def _evidence_row(e):
    return {
        "id": e.pk, "title": e.title or e.get_evidence_type_display(), "type": e.evidence_type,
        "status": e.processing_status, "status_label": e.get_processing_status_display(),
        "received": e.received_at, "files": e.attachments.count(),
    }


def _owned_evidence(request, pk):
    from evidence.models import EvidenceItem

    return EvidenceItem.objects.filter(pk=pk, owner=request.user).first()


@api
def evidence_list(request):
    from evidence.models import EvidenceItem, ProcessingStatus

    if request.method == "POST":
        return evidence_create(request)
    qs = EvidenceItem.objects.filter(owner=request.user).prefetch_related("attachments")
    status = request.GET.get("status", "")
    if status in ProcessingStatus.values:
        qs = qs.filter(processing_status=status)
    counts = {s: EvidenceItem.objects.filter(owner=request.user, processing_status=s).count() for s in ProcessingStatus.values}
    return JsonResponse({"results": [_evidence_row(e) for e in qs[:100]], "counts": counts})


def evidence_create(request):
    from django.core.exceptions import ValidationError

    from audit.services import log_action
    from evidence.models import EvidenceType, ProcessingStatus, SourceType
    from evidence.services import create_evidence
    from ocr_engine.pipeline import process_evidence_item

    uploads = request.FILES.getlist("files")
    text = (request.POST.get("raw_text") or "").strip()
    etype = request.POST.get("evidence_type", EvidenceType.PURCHASE_INVOICE)
    if etype not in EvidenceType.values:
        etype = EvidenceType.PURCHASE_INVOICE
    if not uploads and not text:
        return JsonResponse({"error": "Add a photo, a file or some pasted text."}, status=400)
    try:
        item = create_evidence(
            request.user, title=request.POST.get("title", "")[:255], evidence_type=etype,
            source_type=SourceType.MANUAL_UPLOAD, raw_text=text, uploads=uploads,
        )
    except ValidationError as exc:
        return JsonResponse({"error": "; ".join(exc.messages)}, status=400)
    log_action(request.user, "evidence.create", item, {"source": item.source_type})
    if item.processing_status != ProcessingStatus.DUPLICATE and not uploads:
        process_evidence_item(item)  # pasted text needs no OCR engine
        item.refresh_from_db()
    return JsonResponse(_evidence_row(item), status=201)


@api
@require_GET
def evidence_detail(request, pk):
    from evidence.models import EvidenceType

    e = _owned_evidence(request, pk)
    if not e:
        return JsonResponse({"error": "Not found"}, status=404)
    x = e.latest_extraction()
    data = (x.extracted_data if x else {}) or {}
    lines = data.get("line_items") or []
    return JsonResponse({
        **_evidence_row(e), "duplicate_of": e.duplicate_of_id,
        "attachments": [{"id": a.pk, "name": a.file_name, "image": a.is_image,
                         "url": f"/evidence/{e.pk}/files/{a.pk}/?inline=1"} for a in e.attachments.all()],
        "extracted": data, "confidence": (x.confidence_data if x else {}) or {},
        "raw_text": (x.raw_ocr_text if x else e.raw_text) or "",
        "error": (x.error_message if x else "") or "",
        "first_line": str(lines[0].get("description", ""))[:200] if lines and isinstance(lines[0], dict) else "",
        "types": [{"value": v, "label": l} for v, l in EvidenceType.choices],
        "products": [{"id": p.pk, "name": p.name} for p in request.user.products.all()[:200]],
        "purchases": [{"id": p.pk, "name": f"{p.retailer_name or 'Purchase'} · {p.purchase_date or 'no date'}"} for p in request.user.purchases.all()[:200]],
    })


@api
@require_POST
def evidence_process(request, pk):
    from django.core.exceptions import ValidationError

    from ocr_engine.pipeline import process_evidence_item
    from evidence.models import ProcessingStatus

    e = _owned_evidence(request, pk)
    if not e:
        return JsonResponse({"error": "Not found"}, status=404)
    if settings.SEALIT_OCR_ASYNC:
        if e.processing_status != ProcessingStatus.RECEIVED:
            try:
                e.transition(ProcessingStatus.RECEIVED)
            except ValidationError as exc:
                return JsonResponse({"error": "; ".join(exc.messages)}, status=400)
        return JsonResponse({**_evidence_row(e), "queued": True})
    process_evidence_item(e)
    e.refresh_from_db()
    return JsonResponse({**_evidence_row(e), "queued": False})


@api
@require_POST
def evidence_review(request, pk):
    from audit.services import log_action
    from evidence.forms import ReviewForm
    from evidence.models import ProcessingStatus
    from evidence.services import accept_review

    e = _owned_evidence(request, pk)
    if not e:
        return JsonResponse({"error": "Not found"}, status=404)
    d = body(request)
    if d.get("action") == "reject":
        e.transition(ProcessingStatus.REJECTED)
        log_action(request.user, "evidence.reject", e)
        return JsonResponse({"ok": True, "status": e.processing_status})
    if e.processing_status not in (ProcessingStatus.NEEDS_REVIEW, ProcessingStatus.FAILED):
        return JsonResponse({"error": "This evidence is not waiting for review."}, status=400)
    form = ReviewForm({k: ("" if v is None else v) for k, v in d.items()}, owner=request.user)
    if not form.is_valid():
        return JsonResponse({"error": "Check the highlighted fields.", "fields": {k: v[0] for k, v in form.errors.items()}}, status=400)
    c = form.cleaned_data
    x = e.latest_extraction()
    extracted = (x.extracted_data if x else {}) or {}
    reviewed = {k: c[k] for k in ("retailer", "invoice_number", "order_number", "currency", "subtotal", "tax", "discount",
                                  "delivery_charge", "total", "serial_number")}
    reviewed["purchase_date"] = c["purchase_date"].isoformat() if c["purchase_date"] else ""
    reviewed["line_items"] = extracted.get("line_items", [])
    e.evidence_type = c["evidence_type"]
    e.save(update_fields=["evidence_type", "updated_at"])
    if e.processing_status == ProcessingStatus.FAILED:
        e.transition(ProcessingStatus.NEEDS_REVIEW)
    r = accept_review(e, request.user, reviewed=reviewed, product=c["product"], purchase=c["purchase"],
                      create_purchase=c["create_purchase"], new_product_name=c["new_product_name"].strip(),
                      warranty_months=c["warranty_months"])
    log_action(request.user, "evidence.accept", e, {"created_purchase": bool(r["purchase"]), "created_product": bool(r["product"])})
    w = r.get("warranty")
    return JsonResponse({
        "ok": True, "status": ProcessingStatus.ACCEPTED,
        "product_id": r["product"].pk if r.get("product") else None,
        "warranty_end": w.end_date if w else None, "warranty": bool(w),
        "serial_duplicate": bool(r.get("serial_duplicate")),
    })
