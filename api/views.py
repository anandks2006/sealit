"""Small JSON API for the React app. Session auth + CSRF (same origin); every
query is scoped to request.user, same as the server-rendered views."""
import json
import logging
from functools import wraps
from pathlib import Path

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.core.cache import cache
from django.db import transaction
from django.db.models import Count, Q
from django.http import FileResponse, Http404, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from decimal import Decimal

from products.cost import ownership_cost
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
    return {"email": u.email, "name": u.display_name or u.email.split("@")[0], "is_staff": bool(u.is_staff)}


@api
@require_GET
def categories_list(request):
    from catalog.models import ProductCategory

    return JsonResponse({"results": [
        {"id": c.pk, "name": c.name} for c in ProductCategory.objects.order_by("name")]})


@api
def category_fields(request, category_id):
    from catalog.models import CategoryField, ProductCategory

    category = ProductCategory.objects.filter(pk=category_id).first()
    if not category:
        return JsonResponse({"error": "Not found"}, status=404)
    if request.method == "POST":
        if not request.user.is_staff:
            return JsonResponse({"error": "Only staff can define category fields."}, status=403)
        d = body(request)
        name = str(d.get("name", "")).strip()[:80]
        ftype = d.get("field_type") or "TEXT"
        if not name:
            return JsonResponse({"error": "Field name is required."}, status=400)
        if ftype not in CategoryField.FieldType.values:
            return JsonResponse({"error": "Invalid field type."}, status=400)
        options = [str(o).strip()[:80] for o in (d.get("options") or []) if str(o).strip()]
        if ftype == "SELECT" and not options:
            return JsonResponse({"error": "Choice fields need at least one option."}, status=400)
        from django.db import IntegrityError, transaction

        try:
            # Inner savepoint: a duplicate name must not poison the outer transaction.
            with transaction.atomic():
                field = CategoryField.objects.create(
                    category=category, name=name, field_type=ftype, options=options,
                    required=bool(d.get("required")))
        except IntegrityError:
            return JsonResponse({"error": "A field with that name already exists in this category."}, status=400)
        return JsonResponse({"id": field.pk, "name": field.name, "field_type": field.field_type,
                             "options": field.options, "required": field.required}, status=201)
    return JsonResponse({"results": [
        {"id": f.pk, "name": f.name, "field_type": f.field_type, "options": f.options, "required": f.required}
        for f in category.fields.all()]})


def warranty_json(w, today):
    m = w.meter(today)
    return {
        "id": w.pk, "product_id": w.product_id, "product": w.product.name,
        "provider": w.provider or w.get_coverage_type_display(),
        "status": w.computed_status(today), "status_label": w.effective_status_label,
        "end_date": w.end_date, "days": w.remaining_days(today),
        "registration_deadline": w.registration_deadline, "registration_url": w.registration_url,
        "registered_at": w.registered_at,
        "meter": m,
    }


def product_json(p):
    from products.services import product_health

    w = p.coverage_warranty()
    return {
        "id": p.pk, "name": p.name, "brand": p.brand, "model": p.model,
        "category": p.category.name if p.category_id else None,
        "status": p.current_status, "location": p.location,
        "lent_to": p.lent_to, "lent_at": p.lent_at, "lent_return_due": p.lent_return_due,
        "is_lent": p.is_lent, "loan_overdue": p.loan_overdue,
        "health": product_health(p)["score"],
        "warranty": warranty_json(w, timezone.localdate()) if w else None,
    }


@ensure_csrf_cookie
@require_GET
def session(request):
    u = request.real_user
    acting = request.acting_as
    return JsonResponse({"user": user_json(u) if u.is_authenticated else None,
                         "acting_as": user_json(acting) if acting else None})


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
def product_duplicates(request):
    from products.services import find_duplicate_groups

    return JsonResponse({"groups": find_duplicate_groups(request.user)})


@api
@require_POST
def product_merge(request):
    from audit.services import log_action
    from products.services import merge_products

    d = body(request)
    source = Product.objects.filter(pk=d.get("source_id"), owner=request.user).first()
    target = Product.objects.filter(pk=d.get("target_id"), owner=request.user).first()
    if not source or not target:
        return JsonResponse({"error": "Both products must be yours."}, status=404)
    try:
        merge_products(source, target)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    log_action(request.user, "product.merge", target, {"source_id": source.pk})
    return JsonResponse(product_json(target))


@api
@require_GET
def today(request):
    from datetime import timedelta

    from evidence.models import EvidenceItem, ProcessingStatus
    from purchases.models import Purchase
    from servicing.models import MaintenanceTask
    from warranties.models import WarrantyClaim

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
        "claims": [{"id": c.pk, "product": c.product.name, "status": c.get_status_display(), "follow_up_on": c.follow_up_on,
                    "days_open": (today - c.submitted_at.date()).days}
                   for c in WarrantyClaim.objects.filter(product__owner=request.user, status__in=("SUBMITTED", "IN_PROGRESS"))
                   .select_related("product").order_by("submitted_at")[:5]],
        "maintenance": [{"id": t.pk, "title": t.title, "product": t.product.name, "product_id": t.product_id,
                         "next_due": t.next_due, "days": (t.next_due - today).days}
                        for t in MaintenanceTask.objects.filter(product__owner=request.user, product__current_status="ACTIVE", next_due__lte=today + timedelta(days=14))
                        .select_related("product").order_by("next_due")[:5]],
        "returns": [{"id": p.pk, "retailer": p.retailer_name, "return_by": p.return_by, "days": (p.return_by - today).days}
                    for p in Purchase.objects.filter(owner=request.user, return_by__gte=today,
                                                     return_by__lte=today + timedelta(days=14)).order_by("return_by")[:5]],
        "recent": [product_json(p) for p in products.select_related("category").prefetch_related("warranties").order_by("-created_at")[:4]],
    })


@api
def products(request):
    if request.method == "POST":
        d = body(request)
        name = str(d.get("name", "")).strip()[:200]
        if not name:
            return JsonResponse({"error": "Name is required."}, status=400)
        category = None
        if d.get("category_id") not in (None, "", 0, "0"):
            from catalog.models import ProductCategory

            category = ProductCategory.objects.filter(pk=d.get("category_id")).first()
            if category is None:
                return JsonResponse({"error": "Unknown category."}, status=400)
        p = Product.objects.create(owner=request.user, name=name, brand=str(d.get("brand", "")).strip()[:120],
                                   model=str(d.get("model", "")).strip()[:120], category=category,
                                   location=str(d.get("location", "")).strip()[:120])
        from audit.services import log_action

        log_action(request.user, "product.create", p)
        return JsonResponse(product_json(p), status=201)
    q = request.GET.get("q", "").strip()
    qs = Product.objects.filter(owner=request.user).exclude(current_status=ProductStatus.ARCHIVED)
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(brand__icontains=q) | Q(model__icontains=q)
                       | Q(location__icontains=q)
                       | Q(attributes__value_text__icontains=q)
                       | Q(identifiers__identifier_value__icontains=q)).distinct()
    qs = qs.select_related("category").prefetch_related("warranties")[:200]
    return JsonResponse({"results": [product_json(p) for p in qs]})


@api
@require_POST
def product_identifier_add(request, pk):
    from products.models import IdentifierType, ProductIdentifier
    from products.services import duplicate_identifier_warning

    p = Product.objects.filter(pk=pk, owner=request.user).first()
    if not p:
        return JsonResponse({"error": "Not found"}, status=404)
    d = body(request)
    itype = d.get("identifier_type") or d.get("type") or "SERIAL"
    if itype not in IdentifierType.values:
        return JsonResponse({"error": "Invalid identifier type."}, status=400)
    value = str(d.get("identifier_value") or d.get("value") or "").strip()
    if not value:
        return JsonResponse({"error": "Identifier value is required."}, status=400)
    ident = ProductIdentifier(product=p, identifier_type=itype, identifier_value=value)
    ident.full_clean()
    duplicate = duplicate_identifier_warning(request.user, itype, value, exclude_product=p)
    ident.save()
    return JsonResponse({"id": ident.pk, "type": ident.get_identifier_type_display(), "value": ident.identifier_value,
                         "duplicate_warning": duplicate}, status=201)


@api
@require_POST
def product_lend(request, pk, action="lend"):
    """Lending register: lend (to, optional due date) or return a product."""
    from audit.services import log_action

    p = Product.objects.filter(pk=pk, owner=request.user).first()
    if not p:
        return JsonResponse({"error": "Not found"}, status=404)
    if p.is_archived:
        return JsonResponse({"error": "Archived products can't be lent."}, status=400)
    if action == "lend":
        if p.is_lent:
            return JsonResponse({"error": f"Already lent to {p.lent_to} — mark it returned first."}, status=400)
        to = str(body(request).get("to", "")).strip()[:120]
        if not to:
            return JsonResponse({"error": "Say who you're lending it to."}, status=400)
        p.lent_to = to
        p.lent_at = timezone.localdate()
        p.lent_return_due = _parse_date(body(request).get("return_due"))
        p.save(update_fields=["lent_to", "lent_at", "lent_return_due", "updated_at"])
        log_action(request.user, "product.lend", p, {"to": to})
    elif action == "return":
        p.lent_to = ""
        p.lent_at = None
        p.lent_return_due = None
        p.save(update_fields=["lent_to", "lent_at", "lent_return_due", "updated_at"])
        log_action(request.user, "product.return", p)
    else:
        return JsonResponse({"error": "Unknown action."}, status=400)
    return JsonResponse({"ok": True, "lent_to": p.lent_to, "lent_at": p.lent_at,
                         "lent_return_due": p.lent_return_due, "is_lent": p.is_lent,
                         "loan_overdue": p.loan_overdue})


@api
@require_POST
def product_archive(request, pk, action="archive"):
    p = Product.objects.filter(pk=pk, owner=request.user).first()
    if not p:
        return JsonResponse({"error": "Not found"}, status=404)
    if action == "archive":
        p.archive()
    elif action == "restore":
        p.restore()
    else:
        return JsonResponse({"error": "Unknown action."}, status=400)
    from audit.services import log_action

    log_action(request.user, f"product.{action}", p)
    return JsonResponse({"ok": True, "status": p.current_status})


def _http_url(value):
    """Only http(s) links are stored, so a saved URL can never be a javascript: link."""
    value = str(value or "").strip()
    if not value:
        return ""
    if len(value) > 500 or not value.lower().startswith(("http://", "https://")) or " " in value:
        raise ValueError("Links must start with http:// or https://")
    return value


@api
def product_photos(request, pk):
    """POST one gallery photo (multipart file + optional caption)."""
    from django.core.exceptions import ValidationError

    from evidence.services import validate_upload
    from products.models import ProductPhoto

    product = Product.objects.filter(pk=pk, owner=request.user).first()
    if not product:
        return JsonResponse({"error": "Not found"}, status=404)
    upload = request.FILES.get("photo") or request.FILES.get("image") or (request.FILES.getlist("files") or [None])[0]
    if upload is None:
        return JsonResponse({"error": "Attach a photo file."}, status=400)
    try:
        validate_upload(upload)
    except ValidationError as exc:
        return JsonResponse({"error": "; ".join(exc.messages)}, status=400)
    if not (upload.name or "").lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
        return JsonResponse({"error": "Gallery photos must be images."}, status=400)
    photo = ProductPhoto.objects.create(
        product=product, image=upload, caption=str(request.POST.get("caption", ""))[:200])
    return JsonResponse({"id": photo.pk, "caption": photo.caption,
                         "url": f"/api/products/{pk}/photos/{photo.pk}/"}, status=201)


@api
@require_GET
def product_photo_file(request, pk, photoid):
    from products.models import ProductPhoto

    photo = ProductPhoto.objects.filter(pk=photoid, product__owner=request.user, product_id=pk).first()
    if not photo:
        return JsonResponse({"error": "Not found"}, status=404)
    try:
        return FileResponse(photo.image.open("rb"), as_attachment=False)
    except (FileNotFoundError, OSError):
        return JsonResponse({"error": "File missing"}, status=404)


@api
@require_POST
def product_photo_action(request, pk, photoid, action):
    from django.db import transaction

    from products.models import ProductPhoto

    photo = ProductPhoto.objects.filter(pk=photoid, product__owner=request.user, product_id=pk).first()
    product = Product.objects.filter(pk=pk, owner=request.user).first()
    if not photo or not product:
        return JsonResponse({"error": "Not found"}, status=404)
    if action == "delete":
        photo.image.delete(save=False)
        photo.delete()
        return JsonResponse({"ok": True})
    if action == "main":
        with transaction.atomic():
            if product.image:
                # Preserve the old cover as a gallery photo (same file, no copy).
                ProductPhoto.objects.create(product=product, image=product.image.name, caption="Previous cover photo")
            product.image = photo.image.name
            product.save(update_fields=["image", "updated_at"])
            photo.delete()  # row only; the file now backs the cover
        return JsonResponse({"ok": True})
    return JsonResponse({"error": "Unknown action."}, status=400)


@api
def product_detail(request, pk):
    try:
        p = Product.objects.select_related("category").prefetch_related("warranties", "identifiers", "photos").get(pk=pk, owner=request.user)
    except Product.DoesNotExist:
        return JsonResponse({"error": "Not found"}, status=404)
    if request.method in ("PATCH", "POST"):  # POST too: the SPA's api() helper only does GET/POST
        d = body(request)
        try:
            for field, limit in (("name", 200), ("brand", 120), ("model", 120), ("location", 120)):
                if field in d:
                    value = str(d[field]).strip()[:limit]
                    if field == "name" and not value:
                        return JsonResponse({"error": "Name is required."}, status=400)
                    setattr(p, field, value)
            for field in ("manual_url", "support_url"):
                if field in d:
                    setattr(p, field, _http_url(d[field]))
        except ValueError as exc:
            return JsonResponse({"error": str(exc)}, status=400)
        try:
            with transaction.atomic():
                if "category_id" in d:
                    from catalog.models import ProductCategory
                    from products.models import ProductAttribute

                    if d.get("category_id") in (None, "", 0, "0"):
                        new_category = None
                    else:
                        new_category = ProductCategory.objects.filter(pk=d.get("category_id")).first()
                        if new_category is None:
                            raise ValueError("Unknown category.")
                    old_category_id = p.category_id
                    p.category = new_category
                    if new_category is not None and new_category.pk != old_category_id:
                        # Drop values belonging to the old category's schema.
                        ProductAttribute.objects.filter(product=p).exclude(field__category=new_category).delete()
                    elif new_category is None and old_category_id:
                        ProductAttribute.objects.filter(product=p).delete()
                if "attributes" in d:
                    from catalog.models import CategoryField
                    from products.models import ProductAttribute

                    raw_attrs = d["attributes"]
                    if isinstance(raw_attrs, dict):
                        pairs = list(raw_attrs.items())
                    else:
                        pairs = [(i.get("field_id"), i.get("value")) for i in (raw_attrs or []) if isinstance(i, dict)]
                    for fid, val in pairs:
                        field = CategoryField.objects.filter(pk=fid, category=p.category).first() if p.category_id else None
                        if field is None:
                            raise ValueError("Unknown custom field for this category.")
                        if val is None or (isinstance(val, str) and not val.strip()):
                            ProductAttribute.objects.filter(product=p, field=field).delete()
                            continue
                        attr, _created = ProductAttribute.objects.get_or_create(product=p, field=field)
                        attr.set_value(val)
                        attr.save()
                    if p.category_id:
                        for reqf in p.category.fields.filter(required=True):
                            if not ProductAttribute.objects.filter(product=p, field=reqf).exists():
                                raise ValueError(f"“{reqf.name}” is required for this category.")
                p.save()
        except ValueError as exc:
            return JsonResponse({"error": str(exc)}, status=400)
    elif request.method != "GET":
        return JsonResponse({"error": "Method not allowed"}, status=405)
    today = timezone.localdate()
    out = product_json(p)
    out.update({
        "acquired": p.acquisition_date, "description": p.description,
        "manual_url": p.manual_url, "support_url": p.support_url,
        "cost": {k: (str(v) if isinstance(v, Decimal) else v) for k, v in ownership_cost(p, today).items()},
        "identifiers": [{"type": i.get_identifier_type_display(), "value": i.identifier_value} for i in p.identifiers.all()],
        "warranties": [warranty_json(w, today) for w in p.warranties.all() if not w.cancelled],
        "missing": p.missing_information(),
        "health_detail": __import__("products.services", fromlist=["product_health"]).product_health(p),
        "category_id": p.category_id,
        "attributes": [{"field_id": a.field_id, "name": a.field.name, "type": a.field.field_type,
                        "value": a.display_value} for a in p.attributes.select_related("field").all()],
        "photo_url": f"/api/products/{p.pk}/photo/" if p.image else None,
        "photos": [{"id": ph.pk, "caption": ph.caption, "created_at": ph.created_at,
                    "url": f"/api/products/{p.pk}/photos/{ph.pk}/"} for ph in p.photos.all()],
    })
    return JsonResponse(out)


@api
def warranties(request):
    from django.core.exceptions import ValidationError

    from warranties.models import CoverageType

    today = timezone.localdate()
    if request.method == "POST":
        d = body(request)
        product = Product.objects.filter(pk=d.get("product_id"), owner=request.user).first()
        if not product:
            return JsonResponse({"error": "Choose one of your products."}, status=400)
        coverage = d.get("coverage_type")
        w = Warranty(product=product, provider=str(d.get("provider", ""))[:200],
                     coverage_type=coverage if coverage in CoverageType.values else CoverageType.MANUFACTURER,
                     reference_number=str(d.get("reference_number", ""))[:120],
                     start_date=_parse_date(d.get("start_date")), end_date=_parse_date(d.get("end_date")),
                     claim_contact=str(d.get("claim_contact", ""))[:255],
                     registration_deadline=_parse_date(d.get("registration_deadline")),
                     registration_url=_http_url(d.get("registration_url")))
        try:
            w.full_clean()
        except ValidationError as exc:
            return JsonResponse({"error": "; ".join(exc.messages)}, status=400)
        w.save()
        return JsonResponse(warranty_json(w, today), status=201)
    ws = Warranty.objects.filter(product__owner=request.user).select_related("product").prefetch_related("claims")
    return JsonResponse({"results": [warranty_json(w, today) for w in ws]})


@api
@require_POST
def warranty_mark_registered(request, pk):
    from audit.services import log_action
    from warranties.models import Warranty

    w = Warranty.objects.filter(pk=pk, product__owner=request.user).first()
    if not w:
        return JsonResponse({"error": "Not found"}, status=404)
    if not w.registered_at:
        w.registered_at = _parse_date(body(request).get("registered_at")) or timezone.localdate()
        w.save(update_fields=["registered_at", "updated_at"])
        log_action(request.user, "warranty.registered", w)
    return JsonResponse(warranty_json(w, timezone.localdate()))


def _claim_row(c, today):
    return {"id": c.pk, "product_id": c.product_id, "product": c.product.name, "warranty_id": c.warranty_id,
            "provider": c.warranty.provider, "claim_contact": c.warranty.claim_contact,
            "reference": c.claim_reference, "status": c.status, "status_label": c.get_status_display(),
            "open": c.is_open, "submitted_at": c.submitted_at, "days_open": (today - c.submitted_at.date()).days,
            "follow_up_on": c.follow_up_on, "description": c.description, "resolution": c.resolution}


def _claim_for(request, pk):
    from warranties.models import WarrantyClaim

    return WarrantyClaim.objects.filter(pk=pk, product__owner=request.user).select_related("product", "warranty").first()


@api
def claims(request):
    """GET the user's claims (open first) / POST start a claim on one of their warranties."""
    from datetime import timedelta

    from warranties.models import ClaimUpdate, Warranty, WarrantyClaim

    today = timezone.localdate()
    if request.method == "POST":
        d = body(request)
        warranty = Warranty.objects.filter(pk=d.get("warranty_id"), product__owner=request.user).select_related("product").first()
        if not warranty:
            return JsonResponse({"error": "Choose one of your warranties."}, status=400)
        claim = WarrantyClaim.objects.create(
            warranty=warranty, product=warranty.product, claim_reference=str(d.get("claim_reference", ""))[:120],
            description=str(d.get("description", ""))[:2000], follow_up_on=today + timedelta(days=7))
        ClaimUpdate.objects.create(claim=claim, status=claim.status, note="Claim started.")
        return JsonResponse(_claim_row(claim, today), status=201)
    rows = [_claim_row(c, today) for c in WarrantyClaim.objects.filter(product__owner=request.user).select_related("product", "warranty")]
    rows.sort(key=lambda r: (not r["open"], -r["id"]))
    return JsonResponse({"results": rows})


@api
@require_GET
def claim_detail(request, pk):
    c = _claim_for(request, pk)
    if not c:
        return JsonResponse({"error": "Not found"}, status=404)
    return JsonResponse({**_claim_row(c, timezone.localdate()),
                         "updates": [{"id": u.pk, "status": u.status, "status_label": u.get_status_display() if u.status else "",
                                      "note": u.note, "at": u.created_at} for u in c.updates.all()]})


@api
@require_POST
def claim_update(request, pk):
    """Log what happened: optional status change, note, resolution, next follow-up date."""
    from datetime import timedelta

    from warranties.models import ClaimUpdate, WarrantyClaim

    c = _claim_for(request, pk)
    if not c:
        return JsonResponse({"error": "Not found"}, status=404)
    d = body(request)
    status = d.get("status") or ""
    if status and status not in WarrantyClaim.Status.values:
        return JsonResponse({"error": "Unknown status."}, status=400)
    note = str(d.get("note", "")).strip()[:2000]
    if not status and not note:
        return JsonResponse({"error": "Add a note or change the status."}, status=400)
    today = timezone.localdate()
    if status:
        c.status = status
    if "resolution" in d:
        c.resolution = str(d["resolution"])[:2000]
    if c.is_open:
        c.follow_up_on = _parse_date(d.get("follow_up_on")) or today + timedelta(days=7)
    else:
        c.follow_up_on = None  # nothing left to chase
    c.save()
    ClaimUpdate.objects.create(claim=c, status=status, note=note)
    from audit.services import log_action

    log_action(request.user, "claim.update", c, {"status": c.status})
    return JsonResponse(_claim_row(c, today))


def spa(request, path=""):
    """Serve the built React app (index.html for any client-side route)."""
    if path.startswith(("api/", "admin/", "accounts/", "integrations/")):
        raise Http404("Not found")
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
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(raw_text__icontains=q)
                       | Q(extractions__raw_ocr_text__icontains=q)).distinct()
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
                         "url": f"/api/evidence/{e.pk}/files/{a.pk}/"} for a in e.attachments.all()],
        "extracted": data, "confidence": (x.confidence_data if x else {}) or {},
        "suggested_product": _suggest_product(request.user, data),
        "suggested_purchase": _suggest_purchase(request.user, data),
        "raw_text": (x.raw_ocr_text if x else e.raw_text) or "",
        "error": (x.error_message if x else "") or "",
        "first_line": str(lines[0].get("description", ""))[:200] if lines and isinstance(lines[0], dict) else "",
        "types": [{"value": v, "label": l} for v, l in EvidenceType.choices],
        "products": [{"id": p.pk, "name": p.name} for p in request.user.products.all()[:200]],
        "purchases": [{"id": p.pk, "name": f"{p.retailer_name or 'Purchase'} · {p.purchase_date or 'no date'}"} for p in request.user.purchases.all()[:200]],
    })


def _suggest_product(user, data):
    """The user's own product whose identifier equals a scanned barcode/serial."""
    from products.models import ProductIdentifier

    for key in ("barcode", "qr_code", "imei", "serial_number"):
        value = str(data.get(key) or "").strip()
        ident = value and ProductIdentifier.objects.filter(
            product__owner=user, identifier_value__iexact=value).select_related("product").first()
        if ident:
            return {"id": ident.product_id, "name": ident.product.name, "matched_by": key}
    return None


def _suggest_purchase(user, data):
    """The user's own purchase whose invoice/order number was extracted."""
    from purchases.models import Purchase

    for key, field in (("invoice_number", "invoice_number"), ("order_number", "order_number")):
        value = str(data.get(key) or "").strip()
        if not value:
            continue
        purchase = Purchase.objects.filter(owner=user, **{f"{field}__iexact": value}).first()
        if purchase:
            return {"id": purchase.pk,
                    "name": f"{purchase.retailer_name or 'Purchase'} · {value}",
                    "matched_by": key}
    return None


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
                # Re-queue via PROCESSING (state machine: NEEDS_REVIEW/FAILED
                # cannot jump straight back to RECEIVED).
                if e.processing_status != ProcessingStatus.PROCESSING:
                    e.transition(ProcessingStatus.PROCESSING)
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
    reviewed["return_days"] = c.get("return_days")
    reviewed["barcode"] = extracted.get("barcode", "")
    reviewed["qr_code"] = extracted.get("qr_code", "")
    reviewed["imei"] = extracted.get("imei", "")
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


# ------------------------------------------------------------------- auth --

@require_POST
def register_view(request):
    from accounts.forms import RegisterForm

    form = RegisterForm(body(request))
    if not form.is_valid():
        return JsonResponse({"error": "Check the highlighted fields.",
                             "fields": {k: v[0] for k, v in form.errors.items()}}, status=400)
    user = form.save()
    login(request, user)
    return JsonResponse({"user": user_json(user)}, status=201)


@require_POST
def password_reset_request(request):
    """Email a reset link (manual mail body — no template dependency).
    Always 200 (no account enumeration)."""
    from django.contrib.auth import get_user_model
    from django.contrib.auth.tokens import default_token_generator
    from django.core.mail import send_mail
    from django.utils.encoding import force_bytes
    from django.utils.http import urlsafe_base64_encode

    email = str(body(request).get("email", "")).strip().lower()
    user = get_user_model().objects.filter(email__iexact=email, is_active=True).first()
    if user is not None:
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        token = default_token_generator.make_token(user)
        reset_url = request.build_absolute_uri(f"/reset-password?uid={uid}&token={token}")
        try:
            send_mail("Sealit — reset your password",
                      f"Open this link to set a new Sealit password:\n{reset_url}\n\n"
                      "If you did not request this, ignore this email.",
                      None, [user.email])
        except Exception:
            pass  # never reveal delivery state
    return JsonResponse({"ok": True})


@require_POST
def password_reset_confirm(request):
    from django.contrib.auth import get_user_model
    from django.contrib.auth.forms import SetPasswordForm
    from django.contrib.auth.tokens import default_token_generator
    from django.utils.http import urlsafe_base64_decode

    d = body(request)
    try:
        uid = urlsafe_base64_decode(d.get("uid", "")).decode()
        user = get_user_model().objects.get(pk=uid)
    except Exception:
        return JsonResponse({"error": "This reset link is invalid."}, status=400)
    if not default_token_generator.check_token(user, d.get("token", "")):
        return JsonResponse({"error": "This reset link has expired. Request a new one."}, status=400)
    form = SetPasswordForm(user, {"new_password1": d.get("new_password1", ""), "new_password2": d.get("new_password2", "")})
    if not form.is_valid():
        return JsonResponse({"error": "Check the highlighted fields.",
                             "fields": {k: v[0] for k, v in form.errors.items()}}, status=400)
    form.save()
    return JsonResponse({"ok": True})


# ------------------------------------------------------------------ files --

@api
@require_GET
def product_photo(request, pk):
    p = Product.objects.filter(pk=pk, owner=request.user).first()
    if not p or not p.image:
        return JsonResponse({"error": "Not found"}, status=404)
    try:
        return FileResponse(p.image.open("rb"), as_attachment=False)
    except (FileNotFoundError, OSError):
        return JsonResponse({"error": "File missing"}, status=404)


@api
@require_GET
def evidence_file(request, pk, aid):
    e = _owned_evidence(request, pk)
    if not e:
        return JsonResponse({"error": "Not found"}, status=404)
    a = e.attachments.filter(pk=aid).first()
    if not a:
        return JsonResponse({"error": "Not found"}, status=404)
    try:
        return FileResponse(a.original_file.open("rb"),
                            as_attachment=request.GET.get("download") == "1",
                            filename=a.file_name,
                            content_type=a.content_type or "application/octet-stream")
    except (FileNotFoundError, OSError):
        return JsonResponse({"error": "File missing"}, status=404)


# --------------------------------------------------------------- purchases --

def _purchase_row(p):
    return {"id": p.pk, "retailer": p.retailer_name, "invoice": p.invoice_number,
            "order": p.order_number, "date": p.purchase_date, "currency": p.currency, "return_by": p.return_by,
            "total": str(p.total) if p.total is not None else None, "source": p.source_type}


@api
def purchases(request):
    from decimal import Decimal, InvalidOperation

    from django.db import transaction

    from purchases.models import Purchase, PurchaseItem

    if request.method == "POST":
        d = body(request)
        items = d.get("items") or []
        with transaction.atomic():
            purchase = Purchase.objects.create(
                owner=request.user,
                retailer_name=str(d.get("retailer_name", ""))[:200],
                invoice_number=str(d.get("invoice_number", ""))[:120],
                order_number=str(d.get("order_number", ""))[:120],
                purchase_date=_parse_date(d.get("purchase_date")),
                currency=(str(d.get("currency") or "USD")[:3].upper()),
                total=_parse_decimal(d.get("total")),
                payment_method=str(d.get("payment_method", ""))[:120],
                return_by=_return_by(d.get("return_by"), d.get("return_days"), _parse_date(d.get("purchase_date"))),
                source_type=d.get("source_type") if d.get("source_type") in ("RETAIL_STORE", "MARKETPLACE", "MANUFACTURER", "SECOND_HAND", "GIFT", "OTHER") else "RETAIL_STORE",
                notes=str(d.get("notes", "")),
            )
            for line in items:
                if not isinstance(line, dict) or not str(line.get("description", "")).strip():
                    continue
                product = None
                if line.get("product_id"):
                    product = Product.objects.filter(pk=line["product_id"], owner=request.user).first()
                    if product is None:
                        return JsonResponse({"error": "A purchase item links to another user's product."}, status=400)
                PurchaseItem.objects.create(
                    purchase=purchase, product=product,
                    description=str(line["description"])[:255],
                    quantity=max(1, int(line.get("quantity") or 1)),
                    unit_price=_parse_decimal(line.get("unit_price")),
                )
        return JsonResponse(_purchase_row(purchase), status=201)
    q = request.GET.get("q", "").strip()
    qs = Purchase.objects.filter(owner=request.user)
    if q:
        qs = qs.filter(Q(retailer_name__icontains=q) | Q(invoice_number__icontains=q) | Q(order_number__icontains=q))
    return JsonResponse({"results": [_purchase_row(p) for p in qs.prefetch_related("items")[:100]]})


@api
@require_GET
def purchase_detail(request, pk):
    from purchases.models import Purchase

    p = Purchase.objects.filter(pk=pk, owner=request.user).first()
    if not p:
        return JsonResponse({"error": "Not found"}, status=404)
    return JsonResponse({**_purchase_row(p), "subtotal": str(p.subtotal) if p.subtotal is not None else None,
                         "tax": str(p.tax) if p.tax is not None else None,
                         "discount": str(p.discount) if p.discount is not None else None,
                         "delivery_charge": str(p.delivery_charge) if p.delivery_charge is not None else None,
                         "payment_method": p.payment_method, "notes": p.notes,
                         "items": [{"id": i.pk, "description": i.description, "quantity": i.quantity,
                                    "unit_price": str(i.unit_price) if i.unit_price is not None else None,
                                    "product_id": i.product_id,
                                    "product_name": i.product.name if i.product_id else None} for i in p.items.all()]})


# ------------------------------------------------------- statement import --

def _statement_line_json(line):
    return {
        "id": line.pk, "date": str(line.line_date), "description": line.description,
        "amount": str(line.amount), "balance": str(line.balance) if line.balance is not None else None,
        "status": line.status, "match_score": line.match_score,
        "suggested": (_purchase_row(line.suggested_purchase) if line.suggested_purchase_id else None),
        "matched_purchase_id": line.matched_purchase_id,
    }


@api
@require_POST
def statement_import(request):
    from audit.services import log_action
    from purchases.statements import run_import

    upload = request.FILES.get("file") or request.FILES.get("csv") or request.FILES.get("statement")
    if upload is None:
        return JsonResponse({"error": "Attach a statement CSV file."}, status=400)
    if not (upload.name or "").lower().endswith((".csv", ".tsv", ".txt")):
        return JsonResponse({"error": "Statements must be CSV/TSV text (export from your bank app)."}, status=400)
    raw = upload.read()
    if len(raw) > 5 * 1024 * 1024:
        return JsonResponse({"error": "That file is over 5 MB."}, status=400)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    try:
        statement, counts = run_import(request.user, upload.name, text)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    log_action(request.user, "statement.import", statement, counts)
    return JsonResponse({"id": statement.pk, "source_name": statement.source_name, **counts}, status=201)


@api
@require_GET
def statements_list(request):
    from django.db.models import Count

    from purchases.models import StatementImport

    out = []
    for st in StatementImport.objects.filter(owner=request.user).prefetch_related("lines"):
        counts = {}
        for row in st.lines.values("status").annotate(n=Count("id")):
            counts[row["status"]] = row["n"]
        out.append({
            "id": st.pk, "source_name": st.source_name, "created_at": st.created_at,
            "lines": sum(counts.values()),
            "pending": counts.get("PENDING", 0) + counts.get("SUGGESTED", 0),
            "suggested": counts.get("SUGGESTED", 0),
            "matched": counts.get("MATCHED", 0), "promoted": counts.get("PROMOTED", 0),
            "dismissed": counts.get("DISMISSED", 0), "duplicates": counts.get("DUPLICATE", 0),
            "inflow": counts.get("INFLOW", 0),
        })
    return JsonResponse({"results": out})


@api
@require_GET
def statement_lines(request, pk):
    from purchases.models import StatementImport

    statement = StatementImport.objects.filter(pk=pk, owner=request.user).first()
    if not statement:
        return JsonResponse({"error": "Not found"}, status=404)
    status = (request.GET.get("status") or "review").strip()
    qs = statement.lines.select_related("suggested_purchase").all()
    if status == "review":
        qs = qs.filter(status__in=("PENDING", "SUGGESTED"))
    elif status == "all":
        pass
    elif status:
        qs = qs.filter(status=status)
    return JsonResponse({"results": [_statement_line_json(line) for line in qs]})


def _statement_line_owned(request, pk):
    from purchases.models import StatementLine

    return (StatementLine.objects.select_related("statement", "suggested_purchase")
            .filter(pk=pk, statement__owner=request.user).first())


@api
@require_POST
def statement_line_match(request, pk):
    from audit.services import log_action
    from purchases.models import Purchase, StatementLineStatus

    line = _statement_line_owned(request, pk)
    if not line:
        return JsonResponse({"error": "Not found"}, status=404)
    if line.status not in (StatementLineStatus.PENDING, StatementLineStatus.SUGGESTED):
        return JsonResponse({"error": "That line has already been dealt with."}, status=400)
    d = body(request)
    purchase = Purchase.objects.filter(pk=d.get("purchase_id"), owner=request.user).first()
    if not purchase:
        return JsonResponse({"error": "Pick one of your purchases to link."}, status=404)
    line.matched_purchase = purchase
    line.status = StatementLineStatus.MATCHED
    line.save(update_fields=["matched_purchase", "status"])
    log_action(request.user, "statement.line.match", line, {"purchase_id": purchase.pk})
    return JsonResponse(_statement_line_json(line))


@api
@require_POST
def statement_line_promote(request, pk):
    from audit.services import log_action
    from purchases.models import Purchase, PurchaseItem, StatementLineStatus
    from purchases.statements import clean_retailer

    line = _statement_line_owned(request, pk)
    if not line:
        return JsonResponse({"error": "Not found"}, status=404)
    if line.status not in (StatementLineStatus.PENDING, StatementLineStatus.SUGGESTED):
        return JsonResponse({"error": "That line has already been dealt with."}, status=400)
    if line.amount >= 0:
        return JsonResponse({"error": "Only money-out lines can become purchases."}, status=400)
    d = body(request)
    retailer = str(d.get("retailer_name") or "").strip()[:200] or clean_retailer(line.description)
    purchase_date = _parse_date(d.get("purchase_date")) or line.line_date
    total = _parse_decimal(d.get("total"))
    if total is None or total <= 0:
        total = abs(line.amount)
    purchase = Purchase.objects.create(
        owner=request.user, retailer_name=retailer, purchase_date=purchase_date,
        total=total, source_type="OTHER",
        notes=f"Created from statement line: {line.description}"[:1000],
    )
    PurchaseItem.objects.create(purchase=purchase, description=retailer, quantity=1, line_total=total)
    line.matched_purchase = purchase
    line.status = StatementLineStatus.PROMOTED
    line.save(update_fields=["matched_purchase", "status"])
    log_action(request.user, "statement.line.promote", line, {"purchase_id": purchase.pk})
    return JsonResponse({"line": _statement_line_json(line), "purchase": _purchase_row(purchase)}, status=201)


@api
@require_POST
def statement_line_dismiss(request, pk):
    from purchases.models import StatementLineStatus

    line = _statement_line_owned(request, pk)
    if not line:
        return JsonResponse({"error": "Not found"}, status=404)
    if line.status in (StatementLineStatus.MATCHED, StatementLineStatus.PROMOTED):
        return JsonResponse({"error": "That line is already linked to a purchase."}, status=400)
    line.status = StatementLineStatus.DISMISSED
    line.save(update_fields=["status"])
    return JsonResponse(_statement_line_json(line))


def _return_by(explicit, days, purchase_date):
    """Explicit date wins; else purchase_date + a sane number of days (1..365)."""
    from datetime import timedelta

    date = _parse_date(explicit)
    if date or not purchase_date:
        return date
    try:
        days = int(days)
    except (TypeError, ValueError):
        return None
    return purchase_date + timedelta(days=days) if 1 <= days <= 365 else None


def _parse_date(value):
    from datetime import datetime

    if not value:
        return None
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _parse_decimal(value):
    from decimal import Decimal, InvalidOperation

    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


# ----------------------------------------------------------------- service --

def _task_row(t, today):
    return {"id": t.pk, "title": t.title, "interval_days": t.interval_days, "next_due": t.next_due,
            "last_done": t.last_done, "days": (t.next_due - today).days}


@api
def maintenance(request, pk):
    """GET list / POST create recurring maintenance tasks for one of the user's products."""
    from datetime import timedelta

    from servicing.models import MaintenanceTask

    product = Product.objects.filter(pk=pk, owner=request.user).first()
    if not product:
        return JsonResponse({"error": "Not found"}, status=404)
    today = timezone.localdate()
    if request.method == "POST":
        d = body(request)
        title = str(d.get("title", "")).strip()[:200]
        try:
            days = int(d.get("interval_days"))
        except (TypeError, ValueError):
            days = 0
        if not title or not 1 <= days <= 3650:
            return JsonResponse({"error": "Give the task a name and a repeat interval of 1–3650 days."}, status=400)
        first = _parse_date(d.get("next_due")) or today + timedelta(days=days)
        t = MaintenanceTask.objects.create(product=product, title=title, interval_days=days, next_due=first)
        return JsonResponse(_task_row(t, today), status=201)
    return JsonResponse({"results": [_task_row(t, today) for t in product.maintenance_tasks.all()]})


@api
@require_POST
def maintenance_action(request, pk, action):
    from servicing.models import MaintenanceTask

    t = MaintenanceTask.objects.filter(pk=pk, product__owner=request.user).first()
    if not t:
        return JsonResponse({"error": "Not found"}, status=404)
    if action == "done":
        t.mark_done()
    elif action == "delete":
        t.delete()
        return JsonResponse({"ok": True})
    else:
        return JsonResponse({"error": "Unknown action."}, status=400)
    return JsonResponse(_task_row(t, timezone.localdate()))


@api
@require_POST
def manual_extract(request, pk):
    """Preview maintenance candidates from an uploaded manual. Creates nothing."""
    from servicing.manuals import extract_candidates, extract_manual_text

    product = Product.objects.filter(pk=pk, owner=request.user).first()
    if not product:
        return JsonResponse({"error": "Not found"}, status=404)
    upload = request.FILES.get("manual") or request.FILES.get("file")
    if upload is None:
        return JsonResponse({"error": "Attach the manual (PDF or text file)."}, status=400)
    if (getattr(upload, "size", 0) or 0) > 25 * 1024 * 1024:
        return JsonResponse({"error": "That manual is over 25 MB."}, status=400)
    try:
        text = extract_manual_text(upload, upload.name)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    candidates = extract_candidates(text)
    return JsonResponse({"candidates": candidates, "count": len(candidates)})


@api
@require_POST
def manual_create_tasks(request, pk):
    """Create MaintenanceTasks from reviewed manual candidates (deduped)."""
    from datetime import timedelta

    from audit.services import log_action
    from servicing.models import MaintenanceTask

    product = Product.objects.filter(pk=pk, owner=request.user).first()
    if not product:
        return JsonResponse({"error": "Not found"}, status=404)
    tasks = body(request).get("tasks") or []
    if not isinstance(tasks, list) or not tasks:
        return JsonResponse({"error": "Select at least one task to create."}, status=400)
    if len(tasks) > 50:
        return JsonResponse({"error": "That's a lot of tasks at once — pick up to 50."}, status=400)
    today = timezone.localdate()
    created, skipped = [], 0
    for item in tasks[:50]:
        if not isinstance(item, dict):
            skipped += 1
            continue
        title = str(item.get("title", "")).strip()[:200]
        try:
            days = int(item.get("interval_days"))
        except (TypeError, ValueError):
            days = 0
        if not title or not 1 <= days <= 3650:
            skipped += 1
            continue
        if MaintenanceTask.objects.filter(product=product, title__iexact=title, interval_days=days).exists():
            skipped += 1
            continue
        first_due = _parse_date(item.get("next_due")) or today + timedelta(days=days)
        task = MaintenanceTask.objects.create(product=product, title=title, interval_days=days, next_due=first_due)
        created.append(task.pk)
    if created:
        log_action(request.user, "product.manual_tasks", product, {"created": created, "skipped": skipped})
    return JsonResponse({"created": created, "skipped": skipped}, status=201)


@api
def service_records(request):
    from django.core.exceptions import ValidationError

    from servicing.models import ServiceRecord

    if request.method == "POST":
        d = body(request)
        product = Product.objects.filter(pk=d.get("product_id"), owner=request.user).first()
        if not product:
            return JsonResponse({"error": "Choose one of your products."}, status=400)
        record = ServiceRecord(
            product=product, service_type=str(d.get("service_type", "REPAIR")),
            service_date=_parse_date(d.get("service_date")) or timezone.localdate(),
            provider=str(d.get("provider", ""))[:200], service_centre=str(d.get("service_centre", ""))[:200],
            problem_description=str(d.get("problem_description", "")), diagnosis=str(d.get("diagnosis", "")),
            work_performed=str(d.get("work_performed", "")), parts_replaced=str(d.get("parts_replaced", "")),
            cost=_parse_decimal(d.get("cost")), currency=(str(d.get("currency") or "USD")[:3].upper()),
            notes=str(d.get("notes", "")),
        )
        if d.get("warranty_claim_id"):
            from warranties.models import WarrantyClaim

            claim = WarrantyClaim.objects.filter(pk=d["warranty_claim_id"], product__owner=request.user).first()
            if claim:
                record.warranty_claim = claim
        try:
            record.full_clean()
        except ValidationError as exc:
            return JsonResponse({"error": "; ".join(exc.messages)}, status=400)
        record.save()
        return JsonResponse({"id": record.pk}, status=201)
    qs = ServiceRecord.objects.filter(product__owner=request.user).select_related("product")
    if request.GET.get("product"):
        qs = qs.filter(product_id=request.GET["product"])
    return JsonResponse({"results": [
        {"id": s.pk, "product_id": s.product_id, "product": s.product.name, "type": s.service_type,
         "type_label": s.get_service_type_display(), "date": s.service_date, "provider": s.provider,
         "work": s.work_performed, "cost": str(s.cost) if s.cost is not None else None, "currency": s.currency}
        for s in qs[:100]]})


# ---------------------------------------------------------------- ownership --

def _ownership_row(e):
    return {"id": e.pk, "product_id": e.product_id, "product": e.product.name,
            "type": e.event_type, "type_label": e.get_event_type_display(), "date": e.event_date,
            "previous": e.previous_owner_description, "new_owner": e.new_owner_description,
            "description": e.description, "confirmation": e.get_confirmation_status_display(),
            "transfer_status": e.transfer_status}


@api
def ownership(request):
    from django.contrib.auth import get_user_model

    from ownership.models import OwnershipEvent, OwnershipEventType
    from ownership.services import create_transfer, record_ownership_event

    if request.method == "POST":
        from audit.services import log_action

        d = body(request)
        product = Product.objects.filter(pk=d.get("product_id"), owner=request.user).first()
        if not product:
            return JsonResponse({"error": "Choose one of your products."}, status=400)
        event_type = d.get("event_type")
        if event_type not in OwnershipEventType.values:
            return JsonResponse({"error": "Invalid event type."}, status=400)
        event_date = _parse_date(d.get("event_date")) or timezone.localdate()
        try:
            if d.get("transfer_product"):
                recipient = get_user_model().objects.filter(
                    email__iexact=str(d.get("transfer_recipient_email", "")).strip()).first()
                if not recipient:
                    return JsonResponse({"error": "That person does not have a Sealit account yet."}, status=400)
                event = create_transfer(product, sender=request.user, recipient=recipient,
                                        event_type=event_type, event_date=event_date,
                                        description=str(d.get("description", "")))
            else:
                event = record_ownership_event(
                    product, recorded_by=request.user, event_type=event_type, event_date=event_date,
                    previous_owner_description=str(d.get("previous_owner_description", ""))[:255],
                    new_owner_description=str(d.get("new_owner_description", ""))[:255],
                    description=str(d.get("description", "")),
                    confirmation_status=d.get("confirmation_status") or "USER_RECORDED")
        except Exception as exc:
            return JsonResponse({"error": str(getattr(exc, "message", exc))}, status=400)
        log_action(request.user, "ownership.record_api", event, {"product_id": product.pk})
        return JsonResponse(_ownership_row(event), status=201)
    events = OwnershipEvent.objects.filter(product__owner=request.user).select_related("product")
    received = OwnershipEvent.objects.filter(transfer_recipient=request.user, transfer_status="PENDING").select_related("product", "recorded_by")
    sent = OwnershipEvent.objects.filter(recorded_by=request.user, transfer_status="PENDING").select_related("product", "transfer_recipient")
    return JsonResponse({
        "events": [_ownership_row(e) for e in events[:200]],
        "pending_received": [_ownership_row(e) for e in received],
        "pending_sent": [_ownership_row(e) for e in sent],
        "products": [{"id": p.pk, "name": p.name} for p in request.user.products.all()[:200]],
    })


@api
@require_POST
def ownership_transfer_respond(request, pk, action):
    from django.core.exceptions import ValidationError
    from django.db.models import Q as _Q

    from audit.services import log_action
    from ownership.models import OwnershipEvent
    from ownership.services import accept_transfer, cancel_transfer, reject_transfer

    event = OwnershipEvent.objects.filter(_Q(transfer_recipient=request.user) | _Q(recorded_by=request.user), pk=pk).first()
    if not event:
        return JsonResponse({"error": "Not found"}, status=404)
    fn = {"accept": accept_transfer, "reject": reject_transfer, "cancel": cancel_transfer}.get(action)
    if fn is None:
        return JsonResponse({"error": "Unknown action."}, status=400)
    try:
        fn(event, request.user)
    except ValidationError as exc:
        return JsonResponse({"error": "; ".join(exc.messages)}, status=400)
    log_action(request.user, f"ownership.transfer_{action}", event, {"product_id": event.product_id})
    return JsonResponse({"ok": True, "transfer_status": event.transfer_status})


# ----------------------------------------------------------------- passport --

def _passport_json(product, permissions=None):
    from passports.services import build_passport_context

    ctx = build_passport_context(product)
    today = timezone.localdate()

    def allow(key):
        return permissions is None or key in permissions

    data = {"generated_at": str(ctx["generated_at"]), "permissions": permissions}
    if allow("identity"):
        data["product"] = {"id": product.pk, "name": product.name, "brand": product.brand, "model": product.model,
                           "manufacturer": product.manufacturer, "model_number": product.model_number,
                           "location": product.location,
                           "category": product.category.name if product.category_id else None,
                           "status": product.get_current_status_display(), "description": product.description,
                           "photo_url": f"/api/products/{product.pk}/photo/" if product.image else None}
    if allow("identifiers"):
        data["identifiers"] = [{"type": i.get_identifier_type_display(), "value": i.identifier_value} for i in ctx["identifiers"]]
    if allow("acquisition"):
        data["acquisition"] = {"method": product.get_acquisition_type_display(), "date": product.acquisition_date,
                               "current_owner": ctx["current_owner"]}
    if allow("purchase"):
        data["purchases"] = [{**_purchase_row(p),
                              "items": [{"description": i.description, "quantity": i.quantity,
                                         "unit_price": str(i.unit_price) if i.unit_price is not None else None}
                                        for i in ctx["purchase_items"] if i.purchase_id == p.pk]}
                             for p in ctx["purchases"]]
    if allow("documents"):
        data["documents"] = [{"id": link.evidence_item.pk, "title": link.evidence_item.title or link.evidence_item.get_evidence_type_display(),
                              "type": link.evidence_item.get_evidence_type_display(),
                              "files": [{"id": a.pk, "name": a.file_name} for a in link.evidence_item.attachments.all()]}
                             for link in ctx["evidence_links"]]
    if allow("warranty"):
        data["warranties"] = [warranty_json(w, today) for w in ctx["warranties"]]
    if allow("service"):
        data["service"] = [{"id": s.pk, "date": s.service_date, "type": s.get_service_type_display(),
                            "provider": s.provider, "work": s.work_performed, "problem": s.problem_description}
                           for s in ctx["services"]]
    if allow("ownership"):
        data["ownership"] = [_ownership_row(e) for e in ctx["ownership_events"]]
    data["missing"] = product.missing_information()
    return data


@csrf_exempt
@require_POST
def evidence_share(request):
    """PWA share-target endpoint: other apps (gallery, WhatsApp, Gmail…)
    share a photo/PDF/text straight into the Evidence Inbox.

    CSRF-exempt by necessity (the OS share UI sends no token); protection
    comes from requiring a logged-in session — the session cookie is
    SameSite=Lax by default, so cross-site POSTs won't carry it and land
    on the login redirect instead of creating anything."""
    from django.core.exceptions import ValidationError
    from django.http import HttpResponseRedirect

    from audit.services import log_action
    from evidence.models import EvidenceType, ProcessingStatus, SourceType
    from evidence.services import create_evidence

    if not request.user.is_authenticated:
        return HttpResponseRedirect("/")
    files = request.FILES.getlist("files")
    text = (request.POST.get("text") or request.POST.get("url") or "").strip()
    title = (request.POST.get("title") or "").strip()[:255]
    if not files and not text:
        return HttpResponseRedirect("/evidence/new")
    try:
        item = create_evidence(
            request.user, title=title or "Shared item", evidence_type=EvidenceType.OTHER,
            source_type=SourceType.MANUAL_UPLOAD, raw_text=text, uploads=files)
    except ValidationError:
        return HttpResponseRedirect("/evidence/new")
    log_action(request.user, "evidence.share_create", item, {"files": len(files)})
    if not files and item.processing_status != ProcessingStatus.DUPLICATE:
        from ocr_engine.pipeline import process_evidence_item

        process_evidence_item(item)  # shared text: extract candidates immediately
    return HttpResponseRedirect(f"/evidence/{item.pk}")


@api
@require_GET
def wallet_card_pdf(request, pk):
    from passports.wallet_card import generate_wallet_card_pdf

    product = Product.objects.filter(pk=pk, owner=request.user).first()
    if not product:
        return JsonResponse({"error": "Not found"}, status=404)
    passport_url = request.build_absolute_uri(f"/products/{pk}/passport")
    buffer = generate_wallet_card_pdf(product, passport_url)
    return FileResponse(buffer, as_attachment=True, filename=f"sealit-wallet-card-{pk}.pdf",
                        content_type="application/pdf")


@api
@require_GET
def passport_data(request, pk):
    product = Product.objects.filter(pk=pk, owner=request.user).first()
    if not product:
        return JsonResponse({"error": "Not found"}, status=404)
    return JsonResponse(_passport_json(product))


@api
@require_GET
def claim_kit_pdf(request, pk):
    from django.core.exceptions import ValidationError as _VE  # noqa: F401

    from passports.claim_kit import generate_claim_kit_pdf
    from warranties.models import Warranty, WarrantyClaim

    product = Product.objects.filter(pk=pk, owner=request.user).first()
    if not product:
        return JsonResponse({"error": "Not found"}, status=404)
    warranty = None
    if request.GET.get("warranty_id"):
        warranty = Warranty.objects.filter(pk=request.GET["warranty_id"], product=product).first()
    claim = None
    if request.GET.get("claim_id"):
        claim = WarrantyClaim.objects.filter(pk=request.GET["claim_id"], product=product).first()
    buffer = generate_claim_kit_pdf(
        product, warranty=warranty, claim=claim,
        issue=str(request.GET.get("issue", ""))[:500])
    return FileResponse(buffer, as_attachment=True, filename=f"claim-kit-{pk}.pdf", content_type="application/pdf")


@api
@require_GET
def passport_pdf(request, pk):
    from passports.pdf import generate_passport_pdf
    from passports.sections import SECTION_KEYS
    from passports.services import build_passport_context

    product = Product.objects.filter(pk=pk, owner=request.user).first()
    if not product:
        return JsonResponse({"error": "Not found"}, status=404)
    requested = [s.strip() for s in request.GET.get("sections", "").split(",") if s.strip() in SECTION_KEYS]
    sections = requested or SECTION_KEYS
    passport_url = request.build_absolute_uri(f"/products/{pk}/passport")
    buffer = generate_passport_pdf(product, sections, context=build_passport_context(product), passport_url=passport_url)
    return FileResponse(buffer, as_attachment=True, filename=f"sealit-passport-{pk}.pdf", content_type="application/pdf")


@api
@require_GET
def labels_pdf(request):
    """Printable QR label sheet for the user's products (all, or ?ids=1,2)."""
    from passports.labels import generate_labels_pdf

    qs = Product.objects.filter(owner=request.user).exclude(current_status=ProductStatus.ARCHIVED)
    if request.GET.get("ids"):
        wanted = [int(x) for x in request.GET["ids"].split(",") if x.strip().isdigit()]
        qs = qs.filter(pk__in=wanted)
        if not qs.exists():
            return JsonResponse({"error": "None of those products are yours (or none selected)."}, status=400)
    pairs = [(p, request.build_absolute_uri(f"/products/{p.pk}/passport"))
             for p in qs.order_by("name").prefetch_related("identifiers")]
    buffer = generate_labels_pdf(pairs)
    return FileResponse(buffer, as_attachment=True, filename="sealit-labels.pdf", content_type="application/pdf")


# ------------------------------------------------------- insurance snapshot --

@api
@require_GET
def insurance_snapshot_pdf(request):
    from passports.snapshot import generate_insurance_pdf

    buffer = generate_insurance_pdf(request.user)
    return FileResponse(buffer, as_attachment=True, filename="sealit-insurance-snapshot.pdf",
                        content_type="application/pdf")


@api
@require_GET
def insurance_snapshot_csv(request):
    from django.http import HttpResponse

    from passports.snapshot import inventory_csv

    response = HttpResponse(inventory_csv(request.user), content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="sealit-insurance-snapshot.csv"'
    return response


@api
@require_POST
def evidence_process_all(request):
    """Batch-trigger OCR for every RECEIVED item (gallery-sweep flow).

    Sync mode processes inline (bounded by limit); async mode just leaves
    them queued for the worker and reports the count.
    """
    from evidence.models import EvidenceItem

    try:
        limit = max(1, min(100, int(body(request).get("limit") or 20)))
    except (TypeError, ValueError):
        limit = 20
    waiting = list(
        EvidenceItem.objects.filter(owner=request.user, processing_status="RECEIVED")
        .order_by("created_at")[:limit]
    )
    if settings.SEALIT_OCR_ASYNC:
        return JsonResponse({"queued": len(waiting), "processed": 0, "needs_review": 0, "failed": 0})
    from ocr_engine.pipeline import process_evidence_item

    needs_review = failed = 0
    for item in waiting:
        try:
            process_evidence_item(item)
        except Exception:
            failed += 1
            continue
        item.refresh_from_db(fields=["processing_status"])
        if item.processing_status == "NEEDS_REVIEW":
            needs_review += 1
        elif item.processing_status == "FAILED":
            failed += 1
    return JsonResponse({"queued": 0, "processed": len(waiting),
                         "needs_review": needs_review, "failed": failed})


# ------------------------------------------------------------------ shelfie --

@api
@require_POST
def shelfie_scan(request):
    """One shelf/box photo -> identifier candidates (no creation)."""
    from evidence.shelfie import scan_image_bytes

    uploads = request.FILES.getlist("files") or request.FILES.getlist("file")
    if not uploads:
        return JsonResponse({"error": "Attach a shelf photo first."}, status=400)
    candidates = {}
    errors = []
    for upload in uploads:
        try:
            for cand in scan_image_bytes(upload.read()):
                candidates[(cand["type"], cand["value"].upper())] = cand
        except Exception as exc:
            errors.append(f"{getattr(upload, 'name', 'photo')}: {exc}")
    return JsonResponse({"candidates": sorted(candidates.values(), key=lambda c: -c["confidence"]),
                         "errors": errors})


@api
@require_POST
def products_import_csv(request):
    """Bulk-create products from a CSV upload.

    Columns (case-insensitive, aliases ok): name* brand model category
    location serial/serial_number imei barcode. Rows with no name or with
    an identifier the user already owns are skipped and reported.
    Form field dry_run=1 previews without creating anything.
    """
    import csv
    import io

    from django.db import transaction

    from catalog.models import ProductCategory
    from products.models import IdentifierType, ProductIdentifier

    upload = request.FILES.get("file") or request.FILES.get("csv")
    if upload is None:
        return JsonResponse({"error": "Attach a CSV file."}, status=400)
    if not (upload.name or "").lower().endswith(".csv"):
        return JsonResponse({"error": "That doesn't look like a .csv file."}, status=400)
    try:
        text = upload.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        return JsonResponse({"error": "CSV must be UTF-8 text."}, status=400)
    dry_run = str(request.POST.get("dry_run", "")).lower() in ("1", "true", "on")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return JsonResponse({"error": "CSV has no header row."}, status=400)

    def pick(row, *names):
        lowered = {(k or "").strip().lower(): v for k, v in row.items()}
        for n in names:
            if lowered.get(n):
                return str(lowered[n]).strip()
        return ""

    created, skipped = [], []
    seen_in_file = set()
    with transaction.atomic():
        for lineno, row in enumerate(reader, start=2):
            name = pick(row, "name", "product", "item", "title")[:200]
            if not name:
                skipped.append({"row": lineno, "reason": "missing name"})
                continue
            idents = []
            for itype, aliases in (
                (IdentifierType.SERIAL, ("serial", "serial_number", "s/n", "sn")),
                (IdentifierType.IMEI, ("imei",)),
                (IdentifierType.BARCODE, ("barcode", "ean", "upc")),
            ):
                value = pick(row, *aliases)
                if value:
                    idents.append((itype, value))
            duplicate = False
            for itype, value in idents:
                key = (itype, value.upper())
                if key in seen_in_file or ProductIdentifier.objects.filter(
                        product__owner=request.user, identifier_type=itype,
                        identifier_value__iexact=value).exists():
                    duplicate = True
                    break
                seen_in_file.add(key)
            if duplicate:
                skipped.append({"row": lineno, "reason": "duplicate identifier"})
                continue
            if dry_run:
                skipped.append({"row": lineno, "reason": "preview only"})
                created.append(None)
                continue
            category_name = pick(row, "category")[:120]
            category = None
            if category_name:
                category, _c = ProductCategory.objects.get_or_create(name=category_name)
            product = Product.objects.create(
                owner=request.user, name=name,
                brand=pick(row, "brand")[:120], model=pick(row, "model")[:120],
                location=pick(row, "location", "where")[:120], category=category)
            for itype, value in idents:
                ProductIdentifier.objects.create(product=product, identifier_type=itype, identifier_value=value[:255])
            created.append(product.pk)
    return JsonResponse({"created": [c for c in created if c], "created_count": len(created),
                         "skipped": skipped, "dry_run": dry_run})


@api
@require_POST
def products_bulk_create(request):
    from django.db import transaction

    from products.models import IdentifierType, ProductIdentifier

    d = body(request)
    items = d.get("items") or []
    created_ids = []
    skipped = 0
    with transaction.atomic():
        for line in items:
            if not isinstance(line, dict):
                skipped += 1
                continue
            itype = line.get("identifier_type")
            ivalue = str(line.get("identifier_value") or "").strip()
            if ivalue and itype in IdentifierType.values:
                exists = ProductIdentifier.objects.filter(
                    product__owner=request.user, identifier_type=itype,
                    identifier_value__iexact=ivalue).exists()
                if exists:
                    skipped += 1
                    continue
            name = str(line.get("name") or "").strip()[:200] or (
                f"Scanned item {ivalue}" if ivalue else "")
            if not name:
                skipped += 1
                continue
            product = Product.objects.create(
                owner=request.user, name=name,
                brand=str(line.get("brand", ""))[:120], model=str(line.get("model", ""))[:120],
                location=str(line.get("location", ""))[:120])
            if ivalue and itype in IdentifierType.values:
                ProductIdentifier.objects.create(product=product, identifier_type=itype, identifier_value=ivalue[:255])
            created_ids.append(product.pk)
    return JsonResponse({"created": created_ids, "skipped": skipped}, status=201)


# ------------------------------------------------------------------ sharing --

def _share_link_row(link, request=None):
    row = {"id": link.pk, "product_id": link.product_id, "product": link.product.name,
           "status": link.status, "accessible": link.is_accessible, "expires_at": link.expires_at,
           "view_count": link.view_count, "max_views": link.max_views,
           "has_password": bool(link.password_hash), "permissions": link.permissions}
    return row


@api
def sharing(request):
    from audit.services import log_action
    from evidence.models import EvidenceAttachment
    from sharing.models import PassportShare, ShareLink
    from sharing.services import clean_permissions

    if request.method == "POST":
        return JsonResponse({"error": "Use /api/sharing/links/ or /api/sharing/shares/."}, status=400)
    links = ShareLink.objects.filter(owner=request.user).select_related("product")
    shares = PassportShare.objects.filter(owner=request.user).select_related("product", "recipient_user")
    received = PassportShare.objects.filter(recipient_user=request.user, status="ACTIVE").select_related("product", "owner")
    return JsonResponse({
        "links": [_share_link_row(l) for l in links],
        "shares": [{"id": s.pk, "product_id": s.product_id, "product": s.product.name,
                    "recipient_email": s.recipient_email, "status": s.status, "permissions": s.permissions} for s in shares],
        "received": [{"id": s.pk, "product_id": s.product_id, "product": s.product.name,
                      "from_email": s.owner.email, "permissions": s.permissions} for s in received],
        "products": [{"id": p.pk, "name": p.name} for p in request.user.products.all()[:200]],
        "documents": [{"id": a.pk, "name": f"{a.evidence_item.title or 'Evidence'} — {a.file_name}",
                       "product_ids": [assoc.product_id for assoc in a.evidence_item.associations.all() if assoc.product_id]}
                      for a in EvidenceAttachment.objects.filter(evidence_item__owner=request.user,
                                                                 evidence_item__associations__product__isnull=False)
                      .select_related("evidence_item").prefetch_related("evidence_item__associations").distinct()[:200]],
    })


def _valid_doc_ids(request, product, raw_ids):
    from evidence.models import EvidenceAttachment

    valid = {str(a.pk) for a in EvidenceAttachment.objects.filter(
        evidence_item__owner=request.user, evidence_item__associations__product=product)}
    return [int(i) for i in (raw_ids or []) if str(i) in valid]


@api
@require_POST
def sharing_create_link(request):
    from datetime import timedelta

    from audit.services import log_action
    from sharing.models import ShareLink
    from sharing.services import clean_permissions

    d = body(request)
    product = Product.objects.filter(pk=d.get("product_id"), owner=request.user).first()
    if not product:
        return JsonResponse({"error": "Choose one of your products."}, status=400)
    permissions = clean_permissions(d.get("sections") or [])
    if not permissions:
        return JsonResponse({"error": "Select at least one section to share."}, status=400)
    expires_at = None
    if d.get("expires_in_days"):
        try:
            expires_at = timezone.now() + timedelta(days=max(1, int(d["expires_in_days"])))
        except (TypeError, ValueError):
            return JsonResponse({"error": "expires_in_days must be a number."}, status=400)
    max_views = None
    if d.get("max_views"):
        try:
            max_views = max(1, int(d["max_views"]))
        except (TypeError, ValueError):
            return JsonResponse({"error": "max_views must be a number."}, status=400)
    link, raw_token = ShareLink.create_for(
        product=product, owner=request.user, permissions=permissions,
        document_ids=_valid_doc_ids(request, product, d.get("document_ids")),
        password=(str(d.get("password")) or None) if d.get("password") else None,
        expires_at=expires_at, max_views=max_views)
    log_action(request.user, "sharing.link_create", link, {"product_id": product.pk})
    return JsonResponse({**_share_link_row(link), "url": request.build_absolute_uri(f"/s/{raw_token}/")}, status=201)


RESALE_SECTIONS = ["identity", "image", "warranty", "service", "ownership"]  # no price, invoice or serials


@api
def household(request):
    """Who shares my registry, invites for me, and registries I can switch into."""
    from accounts.models import HouseholdMember

    me = request.real_user
    return JsonResponse({
        "members": [{"id": h.pk, "email": h.member.email, "status": h.status}
                    for h in HouseholdMember.objects.filter(owner=me).select_related("member")],
        "invites": [{"id": h.pk, "owner": user_json(h.owner)["name"], "owner_email": h.owner.email}
                    for h in HouseholdMember.objects.filter(member=me, status="INVITED").select_related("owner")],
        "shared_with_me": [{"owner_id": h.owner_id, "owner": user_json(h.owner)["name"], "membership_id": h.pk}
                           for h in HouseholdMember.objects.filter(member=me, status="ACTIVE").select_related("owner")],
        "acting_as": request.session.get("acting_as") if request.acting_as else None,
    })


@api
@require_POST
def household_action(request, action, pk=None):
    from accounts.models import HouseholdMember, User
    from audit.services import log_action

    me = request.real_user
    d = body(request)
    if action == "invite":
        target = User.objects.filter(email__iexact=str(d.get("email", "")).strip(), is_active=True).first()
        if target is None or target.pk == me.pk:
            # Same answer either way: don't reveal which emails have accounts.
            return JsonResponse({"ok": True, "message": "If that person has a Sealit account, they'll see your invite."})
        HouseholdMember.objects.get_or_create(owner=me, member=target)
        log_action(me, "household.invite", None, {"member": target.pk})
        return JsonResponse({"ok": True, "message": "If that person has a Sealit account, they'll see your invite."})
    link = HouseholdMember.objects.filter(pk=pk).filter(Q(owner=me) | Q(member=me)).first() if pk else None
    if action == "accept":
        if not link or link.member_id != me.pk:
            return JsonResponse({"error": "Not found"}, status=404)
        link.status = "ACTIVE"
        link.save(update_fields=["status"])
        log_action(me, "household.accept", link)
    elif action == "remove":  # owner removes a member, or a member leaves / declines
        if not link:
            return JsonResponse({"error": "Not found"}, status=404)
        if link.member_id == me.pk and request.session.get("acting_as") == link.owner_id:
            request.session.pop("acting_as", None)
        link.delete()
        log_action(me, "household.remove", None, {"owner": link.owner_id, "member": link.member_id})
    elif action == "switch":
        owner_id = d.get("owner_id")
        if owner_id in (None, "", 0):
            request.session.pop("acting_as", None)
        elif HouseholdMember.objects.filter(owner_id=owner_id, member=me, status="ACTIVE").exists():
            request.session["acting_as"] = int(owner_id)
        else:
            return JsonResponse({"error": "Not found"}, status=404)
    else:
        return JsonResponse({"error": "Unknown action."}, status=400)
    return JsonResponse({"ok": True})


@api
@require_POST
def resale_pack(request, pk):
    """Create a 30-day passport link (no financial details) and a ready listing text."""
    from datetime import timedelta

    from audit.services import log_action
    from passports.resale import listing_text
    from sharing.models import ShareLink

    product = Product.objects.filter(pk=pk, owner=request.user).first()
    if not product:
        return JsonResponse({"error": "Not found"}, status=404)
    link, raw = ShareLink.create_for(product=product, owner=request.user, permissions=RESALE_SECTIONS,
                                     expires_at=timezone.now() + timedelta(days=30))
    url = request.build_absolute_uri(f"/s/{raw}/")
    log_action(request.user, "sharing.resale_pack", link, {"product_id": product.pk})
    return JsonResponse({"url": url, "link_id": link.pk, "shared": RESALE_SECTIONS,
                         "listing_text": listing_text(product, url, timezone.localdate())}, status=201)


@api
@require_POST
def sharing_create_share(request):
    from django.contrib.auth import get_user_model

    from audit.services import log_action
    from sharing.models import PassportShare
    from sharing.services import clean_permissions

    d = body(request)
    product = Product.objects.filter(pk=d.get("product_id"), owner=request.user).first()
    if not product:
        return JsonResponse({"error": "Choose one of your products."}, status=400)
    permissions = clean_permissions(d.get("sections") or [])
    if not permissions:
        return JsonResponse({"error": "Select at least one section to share."}, status=400)
    recipient = get_user_model().objects.filter(email__iexact=str(d.get("recipient_email", "")).strip()).first()
    if recipient is None:
        return JsonResponse({"error": "That person does not have a Sealit account yet.", "fields": {"recipient_email": "No such account."}}, status=400)
    if recipient == request.user:
        return JsonResponse({"error": "You cannot share with yourself."}, status=400)
    share = PassportShare.objects.create(
        product=product, owner=request.user, recipient_user=recipient, recipient_email=recipient.email,
        permissions=permissions, document_ids=_valid_doc_ids(request, product, d.get("document_ids")))
    log_action(request.user, "sharing.user_create", share, {"product_id": product.pk})
    return JsonResponse({"id": share.pk, "recipient_email": recipient.email}, status=201)


@api
@require_POST
def sharing_revoke_link(request, pk):
    from audit.services import log_action
    from sharing.models import ShareLink

    link = ShareLink.objects.filter(pk=pk, owner=request.user).first()
    if not link:
        return JsonResponse({"error": "Not found"}, status=404)
    link.revoke()
    log_action(request.user, "sharing.link_revoke", link)
    return JsonResponse({"ok": True})


@api
@require_POST
def sharing_revoke_share(request, pk):
    from audit.services import log_action
    from sharing.models import PassportShare

    share = PassportShare.objects.filter(pk=pk, owner=request.user).first()
    if not share:
        return JsonResponse({"error": "Not found"}, status=404)
    share.revoke()
    log_action(request.user, "sharing.user_revoke", share)
    return JsonResponse({"ok": True})


def _public_link_or_error(request, token, for_file=False):
    """Resolve + gate a public share link. Returns (link, error_response)."""
    from sharing.services import resolve_link

    link = resolve_link(token)
    if link is None or not link.is_accessible:
        return None, JsonResponse({"error": "This link is unavailable (revoked, expired, or views used up)."}, status=404)
    if link.password_hash and not request.session.get(f"share_verified_{link.pk}"):
        return None, JsonResponse({"password_required": True}, status=401)
    return link, None


@require_GET
def public_passport(request, token):
    from audit.services import log_action

    link, error = _public_link_or_error(request, token)
    if error:
        return error
    if not link.register_view():  # atomic: concurrent views can't overshoot max_views
        return JsonResponse({"error": "This link is unavailable (revoked, expired, or views used up)."}, status=404)
    log_action(link.owner, "sharing.link_view", link)
    return JsonResponse(_passport_json(link.product, permissions=link.permissions))


@require_POST
def public_passport_unlock(request, token):
    from sharing.services import resolve_link

    link = resolve_link(token)
    if link is None or not link.is_accessible:
        return JsonResponse({"error": "This link is unavailable."}, status=404)
    # Rate-limit password guessing per link+IP (5 tries -> 15 min lockout).
    key = f"share-pw-fail:{link.pk}:{request.META.get('REMOTE_ADDR', 'unknown')}"
    if cache.get(key, 0) >= 5:
        return JsonResponse({"error": "Too many incorrect attempts. Try again in 15 minutes."}, status=429)
    if not link.check_password(str(body(request).get("password", ""))):
        cache.set(key, cache.get(key, 0) + 1, 15 * 60)
        return JsonResponse({"error": "Incorrect password."}, status=400)
    cache.delete(key)
    request.session[f"share_verified_{link.pk}"] = True
    return JsonResponse({"ok": True})


@require_GET
def public_passport_file(request, token, aid):
    link, error = _public_link_or_error(request, token, for_file=True)
    if error:
        return error
    if "documents" not in (link.permissions or []) or int(aid) not in (link.document_ids or []):
        return JsonResponse({"error": "Not shared."}, status=404)
    from evidence.models import EvidenceAssociation, EvidenceAttachment

    # Serve-time check: if the owner un-associated this document from the
    # product after creating the link, it stops being served immediately.
    still_linked = EvidenceAssociation.objects.filter(
        evidence_item__attachments__pk=aid, product=link.product).exists()
    if not still_linked:
        return JsonResponse({"error": "Not shared."}, status=404)
    a = EvidenceAttachment.objects.filter(pk=aid).first()
    if not a:
        return JsonResponse({"error": "Not found"}, status=404)
    try:
        return FileResponse(a.original_file.open("rb"), as_attachment=True, filename=a.file_name)
    except (FileNotFoundError, OSError):
        return JsonResponse({"error": "File missing"}, status=404)


@require_GET
def public_passport_image(request, token):
    link, error = _public_link_or_error(request, token)
    if error:
        return error
    if not ({"image", "identity"} & set(link.permissions or [])) or not link.product.image:
        return JsonResponse({"error": "Not found"}, status=404)
    try:
        return FileResponse(link.product.image.open("rb"), as_attachment=False)
    except (FileNotFoundError, OSError):
        return JsonResponse({"error": "File missing"}, status=404)


@api
@require_GET
def received_passport(request, pk):
    from sharing.models import PassportShare

    share = PassportShare.objects.filter(pk=pk, recipient_user=request.user, status="ACTIVE").first()
    if not share:
        return JsonResponse({"error": "Not found"}, status=404)
    return JsonResponse(_passport_json(share.product, permissions=share.permissions))


# -------------------------------------------------------------------- gmail --

def _gmail_connection(request):
    return getattr(request.user, "gmail_connection", None)


@api
@require_GET
def gmail_status(request):
    from django.urls import reverse

    from integrations.gmail_service import app_credentials, is_configured
    from integrations.models import GoogleAppConfig

    connection = _gmail_connection(request)
    config = GoogleAppConfig.get_solo()
    if config.is_configured:
        source = "database"
    elif is_configured():
        source = "environment"
    else:
        source = ""
    client_id, _secret = app_credentials()
    return JsonResponse({
        "configured": is_configured(), "source": source,
        "redirect_uri": request.build_absolute_uri(reverse("integrations:callback")),
        "login_redirect_uri": request.build_absolute_uri("/accounts/google/callback/"),
        "is_staff": request.user.is_staff,
        "app_client_id": client_id if request.user.is_staff else "",
        "connection": ({"status": connection.status, "email": connection.email_address,
                        "connected_at": connection.connected_at, "last_sync_at": connection.last_sync_at,
                        "auto_import_enabled": connection.auto_import_enabled,
                        "auto_import_query": connection.auto_import_query,
                        "last_auto_import_at": connection.last_auto_import_at}
                       if connection else None),
    })


@api
@require_POST
def gmail_app_config_save(request):
    from audit.services import log_action
    from integrations.models import GoogleAppConfig

    if not request.user.is_staff:
        return JsonResponse({"error": "Only staff can configure the Gmail app credentials."}, status=403)
    d = body(request)
    client_id = str(d.get("client_id", "")).strip()
    if not client_id:
        return JsonResponse({"error": "Client ID is required."}, status=400)
    config = GoogleAppConfig.get_solo()
    config.client_id = client_id
    if str(d.get("client_secret", "")).strip():
        config.set_client_secret(str(d["client_secret"]).strip())
    config.save()
    log_action(request.user, "gmail.app_config_save", config)
    return JsonResponse({"ok": True, "configured": config.is_configured})


def _gmail_payload_or_error(request):
    from integrations.crypto import decrypt_credentials, encrypt_credentials
    from integrations.gmail_service import refresh_payload
    from integrations.models import GmailConnection

    connection = _gmail_connection(request)
    if not connection or connection.status != GmailConnection.Status.CONNECTED or not connection.encrypted_credentials:
        return None, None, JsonResponse({"error": "Connect Gmail first."}, status=400)
    payload = decrypt_credentials(connection.encrypted_credentials)
    if not payload:
        connection.status = GmailConnection.Status.EXPIRED
        connection.save(update_fields=["status"])
        return None, None, JsonResponse({"error": "Stored Gmail credentials could not be read. Reconnect Gmail."}, status=400)
    try:
        refreshed, was = refresh_payload(payload)
    except Exception:
        connection.status = GmailConnection.Status.EXPIRED
        connection.save(update_fields=["status"])
        return None, None, JsonResponse({"error": "Gmail connection expired or revoked. Reconnect Gmail."}, status=400)
    if was:
        connection.encrypted_credentials = encrypt_credentials(refreshed)
        connection.save(update_fields=["encrypted_credentials"])
        payload = refreshed
    return connection, payload, None


@api
@require_POST
def gmail_auto_import_config(request):
    """Save the user's autopilot settings (saved search + on/off)."""
    from audit.services import log_action

    connection = _gmail_connection(request)
    if not connection:
        return JsonResponse({"error": "Connect Gmail first, then enable autopilot."}, status=400)
    d = body(request)
    connection.auto_import_enabled = bool(d.get("enabled"))
    query = str(d.get("query", "")).strip()
    if query:
        connection.auto_import_query = query[:300]
    connection.save(update_fields=["auto_import_enabled", "auto_import_query"])
    log_action(request.user, "gmail.auto_import_config", connection,
               {"enabled": connection.auto_import_enabled})
    return JsonResponse({"ok": True, "enabled": connection.auto_import_enabled,
                         "query": connection.auto_import_query})


@api
@require_POST
def gmail_disconnect(request):
    import urllib.parse
    import urllib.request

    from audit.services import log_action
    from integrations.crypto import decrypt_credentials

    connection = _gmail_connection(request)
    if connection:
        try:
            payload = decrypt_credentials(connection.encrypted_credentials)
            token = payload.get("refresh_token") or payload.get("token")
            if token:
                data = urllib.parse.urlencode({"token": token}).encode()
                urllib.request.urlopen("https://oauth2.googleapis.com/revoke", data=data, timeout=10)
        except Exception:
            pass
        connection.disconnect()
        log_action(request.user, "gmail.disconnect", connection)
    return JsonResponse({"ok": True})


@api
@require_GET
def gmail_messages(request):
    from integrations.gmail_service import GmailNotConfigured, list_messages

    connection, payload, error = _gmail_payload_or_error(request)
    if error:
        return error
    try:
        found = list_messages(payload, query=request.GET.get("q", ""), max_results=20)
    except GmailNotConfigured as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except Exception:
        from integrations.models import GmailConnection

        connection.status = GmailConnection.Status.EXPIRED
        connection.save(update_fields=["status"])
        return JsonResponse({"error": "Could not list Gmail messages. Reconnect Gmail."}, status=400)
    connection.last_sync_at = timezone.now()
    connection.save(update_fields=["last_sync_at"])
    already = set(connection.imports.values_list("gmail_message_id", flat=True))
    return JsonResponse({"messages": [
        {"id": m["id"], "subject": m["subject"], "from": m["from"], "snippet": m["snippet"],
         "attachments": [a["filename"] for a in m["attachments"]], "imported": m["id"] in already}
        for m in found]})


@api
@require_POST
def gmail_import(request):
    from audit.services import log_action
    from integrations.gmail_service import fetch_message, import_message

    connection, payload, error = _gmail_payload_or_error(request)
    if error:
        return error
    imported = skipped = failed = 0
    for message_id in body(request).get("message_ids") or []:
        try:
            message = fetch_message(payload, str(message_id))
            _item, created = import_message(request.user, connection, message)
            imported += int(created)
            skipped += int(not created)
        except Exception:
            logging.getLogger(__name__).exception("Gmail import of message %s failed", message_id)
            failed += 1
    log_action(request.user, "gmail.import", connection, {"imported": imported, "skipped": skipped, "failed": failed})
    return JsonResponse({"imported": imported, "skipped": skipped, "failed": failed})


# ------------------------------------------------------------- notifications --

def _notification_row(n):
    return {"id": n.pk, "type": n.notification_type, "type_label": n.get_notification_type_display(),
            "title": n.title, "message": n.message, "due_date": n.due_date,
            "read": n.read_at is not None, "created_at": n.created_at}


@api
def notifications(request):
    from notifications.models import Notification

    if request.method == "POST":
        d = body(request)
        title = str(d.get("title", "")).strip()[:200]
        if not title:
            return JsonResponse({"error": "Title is required."}, status=400)
        ntype = d.get("notification_type") if d.get("notification_type") in (Notification.Type.CUSTOM, Notification.Type.MAINTENANCE) else Notification.Type.CUSTOM
        note = Notification.objects.create(
            user=request.user, notification_type=ntype, title=title,
            message=str(d.get("message", "")), due_date=_parse_date(d.get("due_date")))
        return JsonResponse(_notification_row(note), status=201)
    qs = request.user.notifications.all()[:100]
    return JsonResponse({"results": [_notification_row(n) for n in qs],
                         "unread": request.user.notifications.filter(read_at__isnull=True).count()})


@api
@require_POST
def notification_mark_read(request, pk):
    if not request.user.notifications.filter(pk=pk).update(read_at=timezone.now()):
        return JsonResponse({"error": "Not found"}, status=404)
    return JsonResponse({"ok": True})


@api
@require_POST
def notification_mark_all_read(request):
    request.user.notifications.filter(read_at__isnull=True).update(read_at=timezone.now())
    return JsonResponse({"ok": True})


# --------------------------------------------------------------- api tokens --

@api
def tokens(request):
    from accounts.models import ApiToken
    from audit.services import log_action

    if request.method == "POST":
        d = body(request)
        token, raw = ApiToken.create_for(request.user, str(d.get("name", ""))[:80])
        log_action(request.user, "auth.token_create", token)
        return JsonResponse({"id": token.pk, "name": token.name, "token": raw,
                             "masked": token.masked, "created_at": token.created_at}, status=201)
    return JsonResponse({"results": [
        {"id": t.pk, "name": t.name, "masked": t.masked, "created_at": t.created_at,
         "last_used_at": t.last_used_at} for t in request.user.api_tokens.all()]})


@api
@require_POST
def token_revoke(request, pk):
    from audit.services import log_action

    token = request.user.api_tokens.filter(pk=pk).first()
    if not token:
        return JsonResponse({"error": "Not found"}, status=404)
    token.delete()
    log_action(request.user, "auth.token_revoke", token)
    return JsonResponse({"ok": True})


# --------------------------------------------------------------------- push --

@api
@require_GET
def push_status(request):
    from django.conf import settings as dj_settings

    return JsonResponse({
        "enabled": bool(getattr(dj_settings, "SEALIT_VAPID_PUBLIC_KEY", "")),
        "public_key": getattr(dj_settings, "SEALIT_VAPID_PUBLIC_KEY", ""),
        "subscribed": request.user.push_subscriptions.exists(),
    })


@api
@require_POST
def push_subscribe(request):
    from notifications.models import PushSubscription

    d = body(request)
    sub = d.get("subscription") or d
    endpoint = str(sub.get("endpoint") or "")[:1000]
    keys = (sub.get("keys") or {}) if isinstance(sub, dict) else {}
    p256dh = str(keys.get("p256dh") or "")[:255]
    auth = str(keys.get("auth") or "")[:255]
    if not endpoint.startswith("https://") or not p256dh or not auth:
        return JsonResponse({"error": "Invalid subscription."}, status=400)
    PushSubscription.objects.update_or_create(
        endpoint=endpoint, defaults={"user": request.user, "p256dh": p256dh, "auth": auth})
    return JsonResponse({"ok": True}, status=201)


@api
@require_POST
def push_unsubscribe(request):
    endpoint = str(body(request).get("endpoint") or "")[:1000]
    request.user.push_subscriptions.filter(endpoint=endpoint).delete()
    return JsonResponse({"ok": True})


# ------------------------------------------------------------------ account --

@api
def profile(request):
    user = request.user
    if request.method == "POST":
        # JSON or multipart (photo upload): fields come from either.
        if request.content_type and "multipart" in request.content_type:
            d = {k: request.POST.get(k) for k in
                 ("display_name", "preferred_currency", "preferred_date_format", "timezone_name",
                  "email_notifications", "warranty_reminder_days")}
            if d.get("email_notifications") in ("true", "True", "1", "on"):
                d["email_notifications"] = True
            elif "email_notifications" in d:
                d["email_notifications"] = False
            if request.FILES.get("profile_photo") is not None:
                user.profile_photo = request.FILES["profile_photo"]
        else:
            d = body(request)
        for field in ("display_name", "preferred_currency", "preferred_date_format", "timezone_name"):
            if field in d:
                setattr(user, field, str(d[field])[:150])
        if "email_notifications" in d:
            user.email_notifications = bool(d["email_notifications"])
        if "warranty_reminder_days" in d:
            try:
                user.warranty_reminder_days = max(0, int(d["warranty_reminder_days"]))
            except (TypeError, ValueError):
                pass
        try:
            user.full_clean()
        except Exception as exc:
            return JsonResponse({"error": str(getattr(exc, "message_dict", exc))}, status=400)
        user.save()
        return JsonResponse(_profile_row(user))
    return JsonResponse(_profile_row(user))


def _profile_row(user):
    return {"email": user.email, "display_name": user.display_name,
            "preferred_currency": user.preferred_currency, "preferred_date_format": user.preferred_date_format,
            "timezone_name": user.timezone_name, "email_notifications": user.email_notifications,
            "warranty_reminder_days": user.warranty_reminder_days, "has_usable_password": user.has_usable_password(),
            "created_at": user.created_at, "has_photo": bool(user.profile_photo)}


@api
@require_POST
def password_change(request):
    from django.contrib.auth.forms import PasswordChangeForm

    d = body(request)
    form = PasswordChangeForm(request.user, {"old_password": d.get("old_password", ""),
                                              "new_password1": d.get("new_password1", ""),
                                              "new_password2": d.get("new_password2", "")})
    if not form.is_valid():
        return JsonResponse({"error": "Check the highlighted fields.",
                             "fields": {k: v[0] for k, v in form.errors.items()}}, status=400)
    form.save()
    return JsonResponse({"ok": True})


@api
@require_POST
def set_password(request):
    from django.contrib.auth.forms import SetPasswordForm

    if request.user.has_usable_password():
        return JsonResponse({"error": "You already have a password — use Change password."}, status=400)
    d = body(request)
    form = SetPasswordForm(request.user, {"new_password1": d.get("new_password1", ""),
                                          "new_password2": d.get("new_password2", "")})
    if not form.is_valid():
        return JsonResponse({"error": "Check the highlighted fields.",
                             "fields": {k: v[0] for k, v in form.errors.items()}}, status=400)
    form.save()
    return JsonResponse({"ok": True})


@api
@require_GET
def export_data(request):
    from accounts.export_service import build_export_zip

    from audit.services import log_action

    log_action(request.user, "account.export")
    return build_export_zip(request.user)


@api
@require_POST
def demo_seed(request):
    """Load a small realistic demo dataset into an EMPTY registry so new
    users can explore every module instantly. Refuses once products exist
    (your real data is never mixed with demo data by accident)."""
    from datetime import timedelta
    from decimal import Decimal

    from django.db import transaction

    from audit.services import log_action
    from catalog.models import ProductCategory
    from evidence.services import create_evidence
    from notifications.models import Notification
    from notifications.services import notify
    from products.models import ProductIdentifier
    from purchases.models import Purchase, PurchaseItem
    from servicing.models import ServiceRecord
    from warranties.models import Warranty

    if request.user.products.exists():
        return JsonResponse({"error": "Demo data can only be loaded into an empty registry. You already have products."},
                            status=400)
    today = timezone.localdate()
    with transaction.atomic():
        category, _created = ProductCategory.objects.get_or_create(name="Electronics")
        camera = Product.objects.create(
            owner=request.user, category=category, name="EOS R50 Camera", brand="Canon", model="EOS R50",
            manufacturer="Canon Inc.", description="Mirrorless camera kit (demo).",
            acquisition_type="PURCHASED_NEW", acquisition_date=today - timedelta(days=40))
        ProductIdentifier.objects.create(product=camera, identifier_type="SERIAL", identifier_value="DEMO-2026-0042")
        purchase = Purchase.objects.create(
            owner=request.user, retailer_name="TechWorld", invoice_number="INV-DEMO-1",
            purchase_date=today - timedelta(days=40), currency=request.user.preferred_currency or "USD",
            total=Decimal("899.00"))
        PurchaseItem.objects.create(purchase=purchase, product=camera, description="Canon EOS R50 body",
                                    quantity=1, unit_price=Decimal("899.00"))
        Warranty.objects.create(
            product=camera, provider="Canon", coverage_type="MANUFACTURER", reference_number="DEMO-W1",
            start_date=today - timedelta(days=40), end_date=today + timedelta(days=325),
            claim_contact="support@canon.example")
        ServiceRecord.objects.create(
            product=camera, service_type="REPAIR", service_date=today - timedelta(days=6),
            provider="Demo Service Centre", problem_description="Focus hunting in low light",
            work_performed="Firmware updated; sensor cleaned.", currency=request.user.preferred_currency or "USD")
        evidence = create_evidence(
            request.user, title="Demo receipt — TechWorld", evidence_type="PURCHASE_INVOICE",
            source_type="MANUAL_UPLOAD",
            raw_text=(f"TechWorld\nInvoice No: INV-DEMO-1\nDate: {(today - timedelta(days=40)).isoformat()}\n"
                      "Canon EOS R50 x1  899.00\nGrand Total: 899.00 USD\n"))
    # Pasted-text path: no OCR engine needed, lands in Needs Review.
    from ocr_engine.pipeline import process_evidence_item

    process_evidence_item(evidence)
    notify(request.user, Notification.Type.CUSTOM, "Welcome to Sealit",
           "Demo data loaded — explore freely and delete anything you like.",
           dedup_key=f"demo-seed:{request.user.pk}")
    log_action(request.user, "account.demo_seed", camera)
    return JsonResponse({"ok": True, "product_id": camera.pk}, status=201)


@api
@require_POST
def delete_account(request):
    from django.contrib.auth import logout as auth_logout

    from audit.services import log_action
    from evidence.models import EvidenceAttachment

    if str(body(request).get("confirmation", "")).strip().upper() != "DELETE":
        return JsonResponse({"error": "Type DELETE to confirm."}, status=400)
    user = request.user
    log_action(user, "account.delete_requested")
    for attachment in EvidenceAttachment.objects.filter(evidence_item__owner=user):
        try:
            attachment.original_file.delete(save=False)
        except Exception:
            pass
    from products.models import Product

    for product in Product.objects.filter(owner=user).exclude(image=""):
        try:
            product.image.delete(save=False)
        except Exception:
            pass
    if user.profile_photo:
        try:
            user.profile_photo.delete(save=False)
        except Exception:
            pass
    auth_logout(request)
    user.delete()
    return JsonResponse({"ok": True})


# ---- search, yearly report, calendar feed ----------------------------------

@api
@require_GET
def search(request):
    """One box over products, purchases, warranties and service records."""
    from purchases.models import Purchase
    from servicing.models import ServiceRecord

    q = request.GET.get("q", "").strip()[:100]
    if len(q) < 2:
        return JsonResponse({"results": []})
    u, out = request.user, []

    def add(kind, rows):
        out.extend({"kind": kind, **r} for r in rows)

    add("Product", [{"id": p.pk, "title": p.name, "sub": " ".join(filter(None, [p.brand, p.model])), "to": f"/products/{p.pk}"}
                    for p in Product.objects.filter(owner=u).filter(
                        Q(name__icontains=q) | Q(brand__icontains=q) | Q(model__icontains=q)
                        | Q(identifiers__identifier_value__icontains=q)).distinct()[:8]])
    add("Purchase", [{"id": p.pk, "title": p.retailer_name or "Purchase", "sub": " · ".join(filter(None, [p.invoice_number, str(p.purchase_date or "")])), "to": f"/purchases/{p.pk}"}
                     for p in Purchase.objects.filter(owner=u).filter(
                         Q(retailer_name__icontains=q) | Q(invoice_number__icontains=q) | Q(order_number__icontains=q)
                         | Q(items__description__icontains=q)).distinct()[:8]])
    add("Warranty", [{"id": w.pk, "title": f"{w.product.name} — {w.provider or w.get_coverage_type_display()}", "sub": w.reference_number, "to": f"/products/{w.product_id}"}
                     for w in Warranty.objects.filter(product__owner=u).filter(
                         Q(provider__icontains=q) | Q(reference_number__icontains=q)).select_related("product")[:8]])
    add("Service", [{"id": r.pk, "title": f"{r.product.name} — {r.get_service_type_display()}", "sub": str(r.service_date), "to": f"/products/{r.product_id}"}
                    for r in ServiceRecord.objects.filter(product__owner=u).filter(
                        Q(provider__icontains=q) | Q(problem_description__icontains=q) | Q(notes__icontains=q)
                        | Q(work_performed__icontains=q)).select_related("product")[:8]])
    return JsonResponse({"results": out})


@api
@require_GET
def report(request):
    """What the user spent in a year: per currency, never mixing currencies."""
    from purchases.models import Purchase
    from servicing.models import ServiceRecord
    from warranties.models import WarrantyClaim

    u = request.user
    years = sorted({d.year for d in Purchase.objects.filter(owner=u, purchase_date__isnull=False).values_list("purchase_date", flat=True)}
                   | {d.year for d in ServiceRecord.objects.filter(product__owner=u).values_list("service_date", flat=True)}, reverse=True)
    try:
        year = int(request.GET.get("year") or (years[0] if years else timezone.localdate().year))
    except ValueError:
        return JsonResponse({"error": "Bad year."}, status=400)
    cur = {}

    def bucket(c):
        return cur.setdefault(c, {"currency": c, "spent": Decimal(0), "repairs": Decimal(0), "purchases": 0,
                                  "months": [Decimal(0)] * 12, "retailers": {}})

    for p in Purchase.objects.filter(owner=u, purchase_date__year=year):
        b = bucket(p.currency)
        b["purchases"] += 1
        if p.total:
            b["spent"] += p.total
            b["months"][p.purchase_date.month - 1] += p.total
            name = p.retailer_name or "Unknown"
            b["retailers"][name] = b["retailers"].get(name, Decimal(0)) + p.total
    for r in ServiceRecord.objects.filter(product__owner=u, service_date__year=year, cost__isnull=False):
        bucket(r.currency)["repairs"] += r.cost
    claims = WarrantyClaim.objects.filter(product__owner=u, submitted_at__year=year)
    return JsonResponse({
        "year": year, "years": years,
        "claims": {"opened": claims.count(), "resolved": claims.filter(status="RESOLVED").count()},
        "currencies": [{"currency": b["currency"], "spent": str(b["spent"]), "repairs": str(b["repairs"]), "purchases": b["purchases"],
                        "months": [str(m) for m in b["months"]],
                        "top_retailers": [{"name": n, "total": str(t)} for n, t in sorted(b["retailers"].items(), key=lambda x: -x[1])[:5]]}
                       for b in cur.values()],
    })


def _ics_escape(s):
    return str(s).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _ics_fold(line):
    out, b = [], line.encode()
    while len(b) > 74:
        cut = 74
        while b[cut] & 0xC0 == 0x80:  # don't split a UTF-8 character
            cut -= 1
        out.append(b[:cut].decode())
        b = b[cut:]
        b = b" " + b
    out.append(b.decode())
    return "\r\n".join(out)


def build_calendar(user, today):
    """ICS text of everything with a date coming up. All-day events, stable UIDs."""
    from datetime import timedelta

    from purchases.models import Purchase
    from servicing.models import MaintenanceTask
    from warranties.models import WarrantyClaim

    events = []
    for w in Warranty.objects.filter(product__owner=user, cancelled=False, end_date__gte=today).select_related("product"):
        events.append((f"w{w.pk}", w.end_date, f"Warranty ends: {w.product.name}", w.provider))
    for p in Purchase.objects.filter(owner=user, return_by__gte=today):
        events.append((f"r{p.pk}", p.return_by, f"Return window closes: {p.retailer_name or 'purchase'}", p.invoice_number))
    for t in MaintenanceTask.objects.filter(product__owner=user, product__current_status="ACTIVE", next_due__gte=today).select_related("product"):
        events.append((f"m{t.pk}", t.next_due, f"{t.title}: {t.product.name}", ""))
    for c in WarrantyClaim.objects.filter(product__owner=user, follow_up_on__gte=today).select_related("product"):
        events.append((f"c{c.pk}", c.follow_up_on, f"Chase warranty claim: {c.product.name}", c.claim_reference))
    stamp = timezone.now().strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Sealit//EN", "CALSCALE:GREGORIAN", "X-WR-CALNAME:Sealit"]
    for uid, day, title, desc in events:
        lines += ["BEGIN:VEVENT", f"UID:{uid}-{user.pk}@sealit", f"DTSTAMP:{stamp}",
                  f"DTSTART;VALUE=DATE:{day:%Y%m%d}", f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}",
                  f"SUMMARY:{_ics_escape(title)}"]
        if desc:
            lines.append(f"DESCRIPTION:{_ics_escape(desc)}")
        lines += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_ics_escape(title)}", "TRIGGER:-P3D", "END:VALARM", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_ics_fold(line) for line in lines) + "\r\n"


@api
def calendar_info(request, regenerate=False):
    """The secret subscription URL. POST regenerates it (the old one stops working)."""
    import secrets

    if regenerate and request.method != "POST":
        return JsonResponse({"error": "POST only"}, status=405)
    u = request.user
    if regenerate or not u.calendar_token:
        u.calendar_token = secrets.token_urlsafe(24)
        u.save(update_fields=["calendar_token"])
    base = (settings.SEALIT_BASE_URL or request.build_absolute_uri("/")).rstrip("/")
    return JsonResponse({"url": f"{base}/calendar/{u.calendar_token}.ics"})


def calendar_feed(request, token):
    """Unauthenticated by design (calendar apps can't log in): the token is the credential."""
    from django.http import HttpResponse

    from accounts.models import User

    user = User.objects.filter(calendar_token=token, is_active=True).first() if len(token) >= 20 else None
    if not user:
        raise Http404
    resp = HttpResponse(build_calendar(user, timezone.localdate()), content_type="text/calendar; charset=utf-8")
    resp["Cache-Control"] = "private, max-age=900"
    return resp
