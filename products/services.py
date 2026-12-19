from django.utils import timezone

from .models import Product, ProductEvent


def record_event(product, event_type, description="", event_date=None, metadata=None):
    return ProductEvent.objects.create(
        product=product,
        event_type=event_type,
        event_date=event_date or timezone.localdate(),
        description=description,
        metadata=metadata or {},
    )


def product_health(product):
    """Completeness score (0-100) + what's missing, weighted by what matters
    when you actually need the record (claim, sale, insurance).

    Pure read of related objects; `missing` entries carry the points at
    stake so UIs can say "add a photo (+15)".
    """
    checks = []

    def add(points, ok, key, label):
        checks.append({"key": key, "label": label, "points": points, "done": bool(ok)})

    add(15, bool(product.image), "photo", "Add a product photo")
    identifiers = list(product.identifiers.all()) if product.pk else []
    has_serial = any(i.identifier_type in ("SERIAL", "IMEI") for i in identifiers)
    add(20 if has_serial else 10, bool(identifiers), "identifier",
        "Add the serial number" if not identifiers else "Add a serial/IMEI (only other identifiers recorded)")
    # points above: full 20 only when a serial/IMEI exists
    checks[-1]["points"] = 20
    add(25, product.purchase_items.exists() if product.pk else False, "purchase", "Link the purchase/invoice")
    warranties = list(product.warranties.all()) if product.pk else []
    add(15, any(w.end_date for w in warranties), "warranty",
        "Add warranty coverage with an end date" if not warranties else "Add the warranty end date")
    add(10, bool(product.acquisition_date), "acquisition_date", "Record when you got it")
    add(5, bool(product.category_id), "category", "Set a category")
    add(10, product.service_records.exists() if product.pk else False, "service", "Log a service/repair visit")
    score = sum(c["points"] for c in checks if c["done"])
    # Recompute the identifier criterion honestly: without any identifier the
    # 20 points are not earned; with only non-serial identifiers earn 10.
    if not has_serial:
        ident_check = next(c for c in checks if c["key"] == "identifier")
        if ident_check["done"]:
            score -= 10
        ident_check["points"] = 20 if has_serial else 10
    missing = [c for c in checks if not c["done"]]
    return {"score": score, "missing": missing}


def find_duplicate_groups(user):
    """Products sharing an identifier (same type+value) — probable duplicates
    created by scanning the same item twice. Returns list of groups."""
    from .models import ProductIdentifier

    groups = {}
    idents = (
        ProductIdentifier.objects.filter(product__owner=user)
        .exclude(product__current_status="ARCHIVED")
        .select_related("product").order_by("identifier_type", "identifier_value")
    )
    for ident in idents:
        key = (ident.identifier_type, ident.identifier_value.upper())
        group = groups.setdefault(key, {
            "identifier_type": ident.identifier_type,
            "identifier_type_label": ident.get_identifier_type_display(),
            "value": ident.identifier_value,
            "products": [],
        })
        if ident.product_id not in [p["id"] for p in group["products"]]:
            group["products"].append({
                "id": ident.product_id, "name": ident.product.name,
                "brand": ident.product.brand, "model": ident.product.model,
            })
    return [g for g in groups.values() if len(g["products"]) > 1]


def merge_products(source, target):
    """Fold `source` into `target` (same owner): identifiers (deduped),
    purchase items, warranties+claims, services, maintenance tasks,
    ownership events, evidence links and the photo (if target has none)
    all move; source is archived, never hard-deleted. Returns target."""
    from django.db import transaction

    from .models import ProductIdentifier

    if source.pk == target.pk:
        raise ValueError("Cannot merge a product into itself.")
    if source.owner_id != target.owner_id:
        raise ValueError("Products belong to different owners.")
    with transaction.atomic():
        # Identifiers: move unique ones, delete duplicates.
        target_values = {(i.identifier_type, i.identifier_value.upper()) for i in target.identifiers.all()}
        for ident in list(source.identifiers.all()):
            key = (ident.identifier_type, ident.identifier_value.upper())
            if key in target_values:
                ident.delete()
            else:
                ident.product = target
                ident.save(update_fields=["product"])
                target_values.add(key)
        # Everything else hanging off the product via a `product` FK.
        for rel in source._meta.related_objects:
            if rel.get_accessor_name() == "identifiers":
                continue
            field = rel.field
            if field.name != "product":
                continue
            rel.related_model.objects.filter(product=source).update(product=target)
        # Fill blank fields on target from source; keep target photo if any.
        for field in ("brand", "model", "manufacturer", "model_number", "location", "description"):
            if not getattr(target, field) and getattr(source, field):
                setattr(target, field, getattr(source, field))
        if not target.category_id and source.category_id:
            target.category = source.category
        if not target.image and source.image:
            target.image = source.image
        target.save()
        source.archive()
    return target


def duplicate_identifier_warning(owner, identifier_type, value, exclude_product=None):
    """Non-blocking warning when an identifier repeats in the owner's registry."""
    qs = Product.objects.filter(owner=owner, identifiers__identifier_type=identifier_type, identifiers__identifier_value__iexact=value.strip())
    if exclude_product is not None:
        qs = qs.exclude(pk=exclude_product.pk)
    return qs.exists()
