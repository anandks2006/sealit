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


def duplicate_identifier_warning(owner, identifier_type, value, exclude_product=None):
    """Non-blocking warning when an identifier repeats in the owner's registry."""
    qs = Product.objects.filter(owner=owner, identifiers__identifier_type=identifier_type, identifiers__identifier_value__iexact=value.strip())
    if exclude_product is not None:
        qs = qs.exclude(pk=exclude_product.pk)
    return qs.exists()
