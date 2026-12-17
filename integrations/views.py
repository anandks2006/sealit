"""Gmail OAuth redirect endpoints only (no HTML): connect + callback.
Status/messages/import live in the JSON API (api.views gmail_*)."""
import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone

from audit.services import log_action

from .crypto import encrypt_credentials
from .gmail_service import GmailNotConfigured, build_auth_url, exchange_code
from .models import GmailConnection

logger = logging.getLogger(__name__)


@login_required
def gmail_connect(request):
    redirect_uri = request.build_absolute_uri(reverse("integrations:callback"))
    try:
        url, state = build_auth_url(redirect_uri)
    except GmailNotConfigured as exc:
        messages.error(request, str(exc))
        return redirect("/gmail")
    request.session["gmail_redirect_uri"] = redirect_uri
    request.session["gmail_oauth_state"] = state
    return redirect(url)


@login_required
def gmail_callback(request):
    redirect_uri = request.session.pop("gmail_redirect_uri", request.build_absolute_uri(reverse("integrations:callback")))
    expected_state = request.session.pop("gmail_oauth_state", "")
    returned_state = request.GET.get("state", "")
    if expected_state and returned_state != expected_state:
        messages.error(request, "Gmail connection could not be verified (state mismatch). Please try connecting again.")
        return redirect("/gmail")
    code = request.GET.get("code", "")
    if not code:
        messages.error(request, "Google did not return an authorisation code. Gmail was not connected.")
        return redirect("/gmail")
    try:
        payload, email_address = exchange_code(code, redirect_uri, state=expected_state or None)
    except GmailNotConfigured as exc:
        messages.error(request, str(exc))
        return redirect("/gmail")
    except Exception:
        logger.exception("Gmail OAuth code exchange failed")
        messages.error(request, "Connecting Gmail failed. Please try again.")
        return redirect("/gmail")
    connection, _created = GmailConnection.objects.update_or_create(
        user=request.user,
        defaults={
            "email_address": email_address,
            "encrypted_credentials": encrypt_credentials(payload),
            "scopes": " ".join(payload.get("scopes") or []),
            "status": GmailConnection.Status.CONNECTED,
            "connected_at": timezone.now(),
        },
    )
    log_action(request.user, "gmail.connect", connection)
    messages.success(request, "Gmail connected. Choose messages to import into your Evidence Inbox.")
    return redirect("/gmail")
