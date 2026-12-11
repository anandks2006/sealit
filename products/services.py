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


def duplicate_identifier_warning(owner, identifier_type, value, exclude_product=None):
    """Non-blocking warning when an identifier repeats in the owner's registry."""
    qs = Product.objects.filter(owner=owner, identifiers__identifier_type=identifier_type, identifiers__identifier_value__iexact=value.strip())
    if exclude_product is not None:
        qs = qs.exclude(pk=exclude_product.pk)
    return qs.exists()
