from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from audit.services import log_action
from evidence.models import EvidenceAttachment
from passports.services import build_passport_context

from .forms import RegisteredShareForm, ShareLinkForm
from .models import PassportShare, ShareLink
from .services import clean_permissions, resolve_link

User = get_user_model()


def _document_choices(owner, product):
    if product is None:
        return []
    attachments = EvidenceAttachment.objects.filter(
        evidence_item__owner=owner, evidence_item__associations__product=product
    ).distinct()
    return [(str(a.pk), f"{a.evidence_item.title or 'Evidence'} — {a.file_name}") for a in attachments]


def _valid_document_ids(owner, product, raw_ids):
    valid = {str(a.pk) for a in EvidenceAttachment.objects.filter(
        evidence_item__owner=owner, evidence_item__associations__product=product
    )}
    return [int(i) for i in raw_ids if str(i) in valid]


@login_required
def manage_sharing(request):
    product = None
    if request.GET.get("product"):
        product = get_object_or_404(request.user.products.all(), pk=request.GET["product"])
    link_form = ShareLinkForm(owner=request.user, product=product)
    link_form.fields["documents"].choices = _document_choices(request.user, product)
    share_form = RegisteredShareForm(owner=request.user, product=product)
    share_form.fields["documents"].choices = _document_choices(request.user, product)

    if request.method == "POST":
        kind = request.POST.get("kind")
        FormClass = ShareLinkForm if kind == "link" else RegisteredShareForm
        form = FormClass(request.POST, owner=request.user)
        chosen_product = None
        if form.data.get("product"):
            chosen_product = request.user.products.filter(pk=form.data["product"]).first()
        form.fields["documents"].choices = _document_choices(request.user, chosen_product)
        if form.is_valid():
            sections = clean_permissions(form.cleaned_data["sections"])
            doc_ids = _valid_document_ids(request.user, form.cleaned_data["product"], request.POST.getlist("documents"))
            if kind == "link":
                expires_at = None
                if form.cleaned_data.get("expires_in_days"):
                    expires_at = timezone.now() + timedelta(days=form.cleaned_data["expires_in_days"])
                link, raw_token = ShareLink.create_for(
                    product=form.cleaned_data["product"], owner=request.user,
                    permissions=sections, document_ids=doc_ids,
                    password=form.cleaned_data.get("password") or None,
                    expires_at=expires_at, max_views=form.cleaned_data.get("max_views"),
                )
                log_action(request.user, "sharing.link_create", link, {"product_id": link.product_id})
                request.session["just_created_token_once"] = raw_token
                messages.success(request, "Share link created. Copy it now — the full link is shown only once.")
                return redirect("sharing:manage")
            recipient = User.objects.filter(email__iexact=form.cleaned_data["recipient_email"]).first()
            if recipient is None:
                form.add_error("recipient_email", "That person does not have a Sealit account yet.")
            elif recipient == request.user:
                form.add_error("recipient_email", "You cannot share with yourself.")
            else:
                share = PassportShare.objects.create(
                    product=form.cleaned_data["product"], owner=request.user,
                    recipient_user=recipient, recipient_email=recipient.email,
                    permissions=sections, document_ids=doc_ids,
                )
                log_action(request.user, "sharing.user_create", share, {"product_id": share.product_id})
                messages.success(request, f"Passport shared with {recipient.email}.")
                return redirect("sharing:manage")
        if kind == "link":
            link_form = form
        else:
            share_form = form

    just_created_url = None
    raw_once = request.session.pop("just_created_token_once", None)
    if raw_once:
        just_created_url = request.build_absolute_uri(f"/sharing/link/{raw_once}/")

    return render(request, "sharing/manage.html", {
        "link_form": link_form, "share_form": share_form,
        "links": ShareLink.objects.filter(owner=request.user),
        "shares": PassportShare.objects.filter(owner=request.user),
        "received": PassportShare.objects.filter(recipient_user=request.user, status="ACTIVE"),
        "just_created_url": just_created_url,
        "products": request.user.products.all(),
    })


@login_required
@require_POST
def revoke_link(request, pk):
    link = get_object_or_404(ShareLink, pk=pk, owner=request.user)
    link.revoke()
    log_action(request.user, "sharing.link_revoke", link)
    messages.success(request, "Share link revoked. It no longer works.")
    return redirect("sharing:manage")


@login_required
@require_POST
def revoke_share(request, pk):
    share = get_object_or_404(PassportShare, pk=pk, owner=request.user)
    share.revoke()
    log_action(request.user, "sharing.user_revoke", share)
    messages.success(request, "Sharing revoked.")
    return redirect("sharing:manage")


def _shared_context(share_like, link_token=None, share_pk=None):
    context = build_passport_context(share_like.product)
    context["permissions"] = share_like.permissions
    context["share_token"] = link_token
    context["recipient_share_pk"] = share_pk
    context["shared_files"] = EvidenceAttachment.objects.filter(pk__in=share_like.document_ids or [])
    return context


def _shareable_attachment(share_like, attachment_pk):
    """Re-verify at serve time: the file must still belong to the sharer and still be tied to the product."""
    return get_object_or_404(
        EvidenceAttachment.objects.distinct(),
        pk=attachment_pk,
        evidence_item__owner=share_like.owner,
        evidence_item__associations__product=share_like.product,
    )


def _denied(request):
    return render(request, "sharing/denied.html", status=404)


PASSWORD_ATTEMPT_LIMIT = 5
PASSWORD_ATTEMPT_WINDOW = 15 * 60


def _attempt_key(request, link):
    ip = request.META.get("REMOTE_ADDR", "")
    return f"share-pw:{link.pk}:{ip}"


@never_cache
def public_link(request, token):
    link = resolve_link(token)
    if link is None or not link.is_accessible:
        return _denied(request)
    session_key = f"share_verified_{link.pk}"
    if link.password_hash and not request.session.get(session_key):
        if request.method == "POST":
            key = _attempt_key(request, link)
            if cache.get(key, 0) >= PASSWORD_ATTEMPT_LIMIT:
                return render(request, "sharing/password.html",
                              {"token": token, "error": "Too many attempts. Try again in 15 minutes."}, status=429)
            if link.check_password(request.POST.get("password", "")):
                request.session[session_key] = True
                cache.delete(key)
            else:
                cache.add(key, 0, PASSWORD_ATTEMPT_WINDOW)
                cache.incr(key)
                return render(request, "sharing/password.html", {"token": token, "error": "Incorrect password."})
        else:
            return render(request, "sharing/password.html", {"token": token})
    if not link.register_view():
        return _denied(request)
    log_action(link.owner, "sharing.link_view", link)
    return render(request, "sharing/public_passport.html", _shared_context(link, link_token=token))


@never_cache
def public_link_file(request, token, attachment_pk):
    link = resolve_link(token)
    if link is None or not link.is_accessible:
        raise Http404("Not available.")
    if link.password_hash and not request.session.get(f"share_verified_{link.pk}"):
        raise Http404("Not available.")
    if "documents" not in (link.permissions or []) or int(attachment_pk) not in (link.document_ids or []):
        raise Http404("Not available.")
    attachment = _shareable_attachment(link, attachment_pk)
    return FileResponse(attachment.original_file.open("rb"), as_attachment=True, filename=attachment.file_name)


def public_link_image(request, token):
    link = resolve_link(token)
    if link is None or not link.is_accessible:
        raise Http404("Not available.")
    if link.password_hash and not request.session.get(f"share_verified_{link.pk}"):
        raise Http404("Not available.")
    if not ({"image", "identity"} & set(link.permissions or [])):
        raise Http404("Not available.")
    if not link.product.image:
        raise Http404("No image.")
    return FileResponse(link.product.image.open("rb"), as_attachment=False)


@login_required
def recipient_passport(request, pk):
    share = get_object_or_404(PassportShare, pk=pk, recipient_user=request.user)
    if not share.is_active:
        return _denied(request)
    return render(request, "sharing/public_passport.html", _shared_context(share, share_pk=share.pk))


@login_required
def recipient_file(request, pk, attachment_pk):
    share = get_object_or_404(PassportShare, pk=pk, recipient_user=request.user)
    if not share.is_active or "documents" not in (share.permissions or []) or int(attachment_pk) not in (share.document_ids or []):
        raise Http404("Not available.")
    attachment = _shareable_attachment(share, attachment_pk)
    return FileResponse(attachment.original_file.open("rb"), as_attachment=True, filename=attachment.file_name)


@login_required
def recipient_image(request, pk):
    share = get_object_or_404(PassportShare, pk=pk, recipient_user=request.user)
    if not share.is_active or not ({"image", "identity"} & set(share.permissions or [])) or not share.product.image:
        raise Http404("Not available.")
    return FileResponse(share.product.image.open("rb"), as_attachment=False)
