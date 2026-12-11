from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from audit.services import log_action

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.views.decorators.http import require_POST

from .forms import OwnershipEventForm
from .models import OwnershipEvent, TransferStatus
from .services import (
    accept_transfer,
    cancel_transfer,
    create_transfer,
    ownership_timeline,
    record_ownership_event,
    reject_transfer,
)

User = get_user_model()


@login_required
def ownership_list(request):
    events = OwnershipEvent.objects.filter(product__owner=request.user).select_related("product")
    product_pk = request.GET.get("product", "")
    if product_pk:
        events = events.filter(product_id=product_pk)
    return render(request, "ownership/list.html", {
        "events": events, "products": request.user.products.all(), "selected_product": product_pk,
        "pending_received": OwnershipEvent.objects.filter(
            transfer_recipient=request.user, transfer_status=TransferStatus.PENDING
        ).select_related("product", "recorded_by"),
        "pending_sent": OwnershipEvent.objects.filter(
            recorded_by=request.user, transfer_status=TransferStatus.PENDING
        ).select_related("product", "transfer_recipient"),
    })


@login_required
def ownership_create(request):
    product = None
    if request.GET.get("product"):
        product = get_object_or_404(request.user.products.all(), pk=request.GET["product"])
    if request.method == "POST":
        form = OwnershipEventForm(request.POST, owner=request.user)
        if form.is_valid():
            data = form.cleaned_data
            prod = data.pop("product")
            do_transfer = data.pop("transfer_product")
            recipient_email = data.pop("transfer_recipient_email")
            if do_transfer:
                recipient = User.objects.filter(email__iexact=recipient_email).first()
                if recipient is None:
                    form.add_error("transfer_recipient_email", "That person does not have a Sealit account yet. Record the event without Sealit transfer instead.")
                elif recipient == request.user:
                    form.add_error("transfer_recipient_email", "You cannot transfer a product to yourself.")
                else:
                    event = create_transfer(
                        prod, sender=request.user, recipient=recipient,
                        event_type=data["event_type"], event_date=data["event_date"],
                        description=data.get("description", ""),
                    )
                    log_action(request.user, "ownership.transfer_create", event, {"product_id": prod.pk, "recipient_id": recipient.pk})
                    messages.success(request, f"Transfer sent to {recipient.email}. The product stays yours until they accept.")
                    return redirect("ownership:list")
            else:
                event = record_ownership_event(prod, recorded_by=request.user, **data)
                log_action(request.user, "ownership.record", event, {"product_id": prod.pk})
                messages.success(request, "Ownership event recorded. Earlier history is preserved.")
                return redirect("ownership:list")
    else:
        form = OwnershipEventForm(owner=request.user, product=product)
    return render(request, "ownership/form.html", {"form": form, "title": "Record ownership event"})


@login_required
@require_POST
def transfer_accept(request, pk):
    event = get_object_or_404(OwnershipEvent, pk=pk)
    try:
        accept_transfer(event, request.user)
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
    else:
        log_action(request.user, "ownership.transfer_accept", event, {"product_id": event.product_id})
        messages.success(request, "Transfer accepted — this product is now yours, with its full history.")
    return redirect("ownership:list")


@login_required
@require_POST
def transfer_reject(request, pk):
    event = get_object_or_404(OwnershipEvent, pk=pk)
    try:
        reject_transfer(event, request.user)
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
    else:
        log_action(request.user, "ownership.transfer_reject", event, {"product_id": event.product_id})
        messages.success(request, "Transfer rejected. The product stays with its current owner.")
    return redirect("ownership:list")


@login_required
@require_POST
def transfer_cancel(request, pk):
    event = get_object_or_404(OwnershipEvent, pk=pk)
    try:
        cancel_transfer(event, request.user)
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
    else:
        log_action(request.user, "ownership.transfer_cancel", event, {"product_id": event.product_id})
        messages.success(request, "Transfer cancelled.")
    return redirect("ownership:list")


@login_required
def ownership_product_timeline(request, pk):
    product = get_object_or_404(request.user.products.all(), pk=pk)
    return render(request, "ownership/timeline.html", {
        "product": product, "events": ownership_timeline(product),
    })
