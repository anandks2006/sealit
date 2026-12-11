from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render

from audit.services import log_action

from .forms import PurchaseForm, purchase_item_formset
from .models import Purchase


def owned_purchase(request, pk):
    return get_object_or_404(Purchase, pk=pk, owner=request.user)


@login_required
def purchase_list(request):
    purchases = Purchase.objects.filter(owner=request.user)
    q = request.GET.get("q", "").strip()
    if q:
        purchases = purchases.filter(
            Q(retailer_name__icontains=q) | Q(invoice_number__icontains=q) | Q(order_number__icontains=q)
        )
    paginator = Paginator(purchases.prefetch_related("items"), 20)
    page = paginator.get_page(request.GET.get("page"))
    return render(request, "purchases/list.html", {"page": page, "q": q})


@login_required
def purchase_detail(request, pk):
    purchase = owned_purchase(request, pk)
    from evidence.models import EvidenceAssociation

    context = {
        "purchase": purchase,
        "items": purchase.items.select_related("product"),
        "evidence_links": EvidenceAssociation.objects.filter(purchase=purchase).select_related("evidence_item"),
    }
    return render(request, "purchases/detail.html", context)


@login_required
def _formset_view(request, purchase=None):
    ItemFormSet = purchase_item_formset()
    if request.method == "POST":
        form = PurchaseForm(request.POST, instance=purchase)
        formset = ItemFormSet(request.POST, instance=purchase or Purchase(), prefix="items")
        # Scope product choices to the current user (never trust client ids).
        for f in formset.forms:
            f.fields["product"].queryset = request.user.products.all()
        if form.is_valid() and formset.is_valid():
            with transaction.atomic():
                saved = form.save(commit=False)
                saved.owner = request.user
                saved.save()
                formset.instance = saved
                formset.save()
            log_action(request.user, "purchase.save", saved)
            messages.success(request, "Purchase saved.")
            return redirect("purchases:detail", pk=saved.pk), None, None
        return None, form, formset
    form = PurchaseForm(instance=purchase)
    formset = ItemFormSet(instance=purchase or Purchase(), prefix="items")
    for f in formset.forms:
        f.fields["product"].queryset = request.user.products.all()
    return None, form, formset


@login_required
def purchase_create(request):
    redirect_response, form, formset = _formset_view(request)
    if redirect_response:
        return redirect_response
    return render(request, "purchases/form.html", {"form": form, "formset": formset, "title": "Add purchase"})


@login_required
def purchase_edit(request, pk):
    purchase = owned_purchase(request, pk)
    redirect_response, form, formset = _formset_view(request, purchase=purchase)
    if redirect_response:
        return redirect_response
    return render(request, "purchases/form.html", {"form": form, "formset": formset, "title": "Edit purchase", "purchase": purchase})
