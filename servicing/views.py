from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from audit.services import log_action

from .forms import ServiceRecordForm
from .models import ServiceRecord


def owned_service(request, pk):
    return get_object_or_404(ServiceRecord, pk=pk, product__owner=request.user)


@login_required
def service_list(request):
    records = ServiceRecord.objects.filter(product__owner=request.user).select_related("product")
    q = request.GET.get("q", "").strip()
    product_pk = request.GET.get("product", "")
    if product_pk:
        records = records.filter(product_id=product_pk)
    if q:
        records = records.filter(
            Q(provider__icontains=q) | Q(problem_description__icontains=q) | Q(work_performed__icontains=q)
        )
    paginator = Paginator(records, 20)
    page = paginator.get_page(request.GET.get("page"))
    return render(request, "servicing/list.html", {"page": page, "q": q, "products": request.user.products.all()})


@login_required
def service_create(request):
    product = None
    if request.GET.get("product"):
        product = get_object_or_404(request.user.products.all(), pk=request.GET["product"])
    if request.method == "POST":
        form = ServiceRecordForm(request.POST, owner=request.user)
        if form.is_valid():
            record = form.save()
            log_action(request.user, "service.create", record)
            messages.success(request, "Service record added.")
            return redirect("servicing:list")
    else:
        form = ServiceRecordForm(owner=request.user, product=product)
    return render(request, "servicing/form.html", {"form": form, "title": "Add service record"})


@login_required
def service_edit(request, pk):
    record = owned_service(request, pk)
    if request.method == "POST":
        form = ServiceRecordForm(request.POST, owner=request.user, instance=record)
        if form.is_valid():
            form.save()
            log_action(request.user, "service.update", record)
            messages.success(request, "Service record updated.")
            return redirect("servicing:list")
    else:
        form = ServiceRecordForm(owner=request.user, instance=record)
    return render(request, "servicing/form.html", {"form": form, "title": "Edit service record", "record": record})


@login_required
@require_POST
def service_delete(request, pk):
    record = owned_service(request, pk)
    record.delete()
    log_action(request.user, "service.delete", record)
    messages.success(request, "Service record deleted.")
    return redirect("servicing:list")
