from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from audit.services import log_action

from .forms import IdentifierForm, ProductEventForm, ProductForm
from .models import Product, ProductIdentifier, ProductStatus
from .services import duplicate_identifier_warning, record_event


def owned_product(request, pk):
    return get_object_or_404(Product, pk=pk, owner=request.user)


@login_required
def product_list(request):
    products = Product.objects.filter(owner=request.user).select_related("category").prefetch_related("identifiers", "warranties")
    q = request.GET.get("q", "").strip()
    category = request.GET.get("category", "")
    status = request.GET.get("status", "")
    if q:
        products = products.filter(
            Q(name__icontains=q) | Q(brand__icontains=q) | Q(model__icontains=q)
            | Q(model_number__icontains=q) | Q(manufacturer__icontains=q)
            | Q(identifiers__identifier_value__icontains=q)
        ).distinct()
    if category:
        products = products.filter(category_id=category)
    if status in ProductStatus.values:
        products = products.filter(current_status=status)
    else:
        products = products.exclude(current_status=ProductStatus.ARCHIVED)
    paginator = Paginator(products, 20)
    page = paginator.get_page(request.GET.get("page"))
    from catalog.models import ProductCategory

    return render(request, "products/list.html", {
        "page": page, "q": q, "categories": ProductCategory.objects.all(),
        "status": status, "statuses": ProductStatus.choices,
    })


@login_required
def product_create(request):
    if request.method == "POST":
        form = ProductForm(request.POST, request.FILES)
        if form.is_valid():
            product = form.save(commit=False)
            product.owner = request.user
            product.save()
            record_event(product, "REGISTERED", f"Registered as {product.get_acquisition_type_display()}.", product.acquisition_date)
            log_action(request.user, "product.create", product)
            messages.success(request, "Product registered.")
            return redirect("products:detail", pk=product.pk)
    else:
        form = ProductForm()
    return render(request, "products/form.html", {"form": form, "title": "Add product"})


@login_required
def product_detail(request, pk):
    product = owned_product(request, pk)
    purchase_items = product.purchase_items.select_related("purchase")
    context = {
        "product": product,
        "identifiers": product.identifiers.all(),
        "identifier_form": IdentifierForm(),
        "events": product.events.all(),
        "event_form": ProductEventForm(),
        "purchase_items": purchase_items,
        "missing": product.missing_information(),
    }
    # Related histories (imported lazily so apps load in any order).
    from ownership.models import OwnershipEvent
    from ownership.services import ownership_timeline
    from servicing.models import ServiceRecord
    from warranties.models import Warranty

    context["warranties"] = list(Warranty.objects.filter(product=product).select_related("product"))
    for w in context["warranties"]:
        w.effective_status = w.computed_status()
    context["services"] = ServiceRecord.objects.filter(product=product)
    context["ownership_events"] = ownership_timeline(product)

    from evidence.models import EvidenceAssociation

    context["evidence_links"] = (
        EvidenceAssociation.objects.filter(product=product)
        .select_related("evidence_item")
    )
    return render(request, "products/detail.html", context)


@login_required
def product_edit(request, pk):
    product = owned_product(request, pk)
    if request.method == "POST":
        form = ProductForm(request.POST, request.FILES, instance=product)
        if form.is_valid():
            form.save()
            log_action(request.user, "product.update", product)
            messages.success(request, "Product updated.")
            return redirect("products:detail", pk=product.pk)
    else:
        form = ProductForm(instance=product)
    return render(request, "products/form.html", {"form": form, "title": "Edit product", "product": product})


@login_required
@require_POST
def product_archive(request, pk):
    product = owned_product(request, pk)
    product.archive()
    log_action(request.user, "product.archive", product)
    messages.success(request, "Product archived. Its history is preserved.")
    return redirect("products:list")


@login_required
@require_POST
def product_restore(request, pk):
    product = owned_product(request, pk)
    product.restore()
    messages.success(request, "Product restored.")
    return redirect("products:detail", pk=product.pk)


@login_required
@require_POST
def identifier_add(request, pk):
    product = owned_product(request, pk)
    form = IdentifierForm(request.POST)
    if form.is_valid():
        ident = form.save(commit=False)
        ident.product = product
        ident.clean()
        ident.save()
        if duplicate_identifier_warning(request.user, ident.identifier_type, ident.identifier_value, exclude_product=product):
            messages.warning(request, "Heads up: another of your products already has this identifier. It was saved anyway — check for a typo.")
        log_action(request.user, "product.identifier_add", product, {"type": ident.identifier_type})
        return redirect("products:detail", pk=product.pk)
    messages.error(request, "Could not add that identifier. Check the value and try again.")
    return redirect("products:detail", pk=product.pk)


@login_required
@require_POST
def identifier_delete(request, pk, identifier_pk):
    product = owned_product(request, pk)
    get_object_or_404(ProductIdentifier, pk=identifier_pk, product=product)
    ProductIdentifier.objects.filter(pk=identifier_pk, product=product).delete()
    return redirect("products:detail", pk=product.pk)


@login_required
@require_POST
def event_add(request, pk):
    product = owned_product(request, pk)
    form = ProductEventForm(request.POST)
    if form.is_valid():
        event = form.save(commit=False)
        event.product = product
        event.save()
        return redirect("products:detail", pk=product.pk)
    messages.error(request, "Could not add that event. Check the date and try again.")
    return redirect("products:detail", pk=product.pk)


@login_required
def product_photo(request, pk):
    product = owned_product(request, pk)
    if not product.image:
        raise Http404("No photograph for this product.")
    try:
        return FileResponse(product.image.open("rb"), as_attachment=False)
    except (FileNotFoundError, OSError):
        raise Http404("Photograph file is missing.")


@login_required
def claim_kit(request, pk):
    """Everything a support desk asks for, on one printable page."""
    from evidence.models import EvidenceAssociation
    from servicing.models import ServiceRecord
    from warranties.models import Warranty, WarrantyStatus

    product = owned_product(request, pk)
    warranties = list(Warranty.objects.filter(product=product).prefetch_related("claims"))
    for w in warranties:
        w.effective_status = w.computed_status()
    covering = [w for w in warranties if w.effective_status not in (WarrantyStatus.EXPIRED, WarrantyStatus.CANCELLED, WarrantyStatus.UNKNOWN)]
    primary = min(covering, key=lambda w: w.end_date or w.start_date) if covering else None
    first_item = product.purchase_items.select_related("purchase").first()
    serial = product.identifiers.first()
    documents = [
        attachment
        for link in EvidenceAssociation.objects.filter(product=product, evidence_item__owner=request.user)
        .select_related("evidence_item").prefetch_related("evidence_item__attachments")
        for attachment in link.evidence_item.attachments.all()
    ]
    lines = [f"Hello, I'd like to make a warranty claim for my {product}."]
    if serial:
        lines.append(f"{serial.get_identifier_type_display()}: {serial.identifier_value}")
    purchased = (first_item.purchase.purchase_date if first_item else None) or product.acquisition_date
    if purchased:
        lines.append(f"Purchased: {purchased}")
    if primary and primary.reference_number:
        lines.append(f"Warranty reference: {primary.reference_number}")
    lines.append("The issue: <describe the problem>")
    lines.append("I can provide the invoice and product details on request. Thank you.")
    return render(request, "products/claim_kit.html", {
        "product": product, "primary": primary, "warranties": warranties, "serial": serial,
        "purchased": purchased, "retailer": first_item.purchase.retailer_name if first_item else "",
        "documents": documents, "services": ServiceRecord.objects.filter(product=product),
        "message": "\n".join(lines),
    })
