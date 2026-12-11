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
