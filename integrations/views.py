import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from audit.services import log_action

from .crypto import decrypt_credentials, encrypt_credentials
from .gmail_service import (
    GmailNotConfigured,
    build_auth_url,
    exchange_code,
    fetch_message,
    import_message,
    is_configured,
    list_messages,
    refresh_payload,
)
from django.core.exceptions import PermissionDenied

from .forms import GoogleAppConfigForm
from .gmail_service import app_credentials
from .models import GmailConnection, GoogleAppConfig

logger = logging.getLogger(__name__)


@login_required
def gmail_status(request):
    connection = getattr(request.user, "gmail_connection", None)
    app_config = GoogleAppConfig.get_solo()
    # Where do the effective app credentials come from? (for the status text)
    if app_config.is_configured:
        source = "saved in Sealit (encrypted)"
    elif is_configured():
        source = "environment variables (fallback)"
    else:
        source = ""
    form = GoogleAppConfigForm(initial={"client_id": app_config.client_id}) if request.user.is_staff else None
    return render(request, "integrations/gmail_status.html", {
        "configured": is_configured(),
        "configured_source": source,
        "connection": connection,
        "redirect_uri": request.build_absolute_uri(reverse("integrations:callback")),
        "app_config_form": form,
    })


@login_required
@require_POST
def gmail_app_config_save(request):
    """Staff-only: save the Sealit app OAuth client (secret stored encrypted)."""
    if not request.user.is_staff:
        raise PermissionDenied("Only staff can configure the Gmail app credentials.")
    form = GoogleAppConfigForm(request.POST)
    if form.is_valid():
        config = GoogleAppConfig.get_solo()
        config.client_id = form.cleaned_data["client_id"].strip()
        raw_secret = form.cleaned_data["client_secret"].strip()
        if raw_secret:
            config.set_client_secret(raw_secret)
        config.save()
        log_action(request.user, "gmail.app_config_save", config)
        messages.success(request, "Google app credentials saved (secret encrypted). Users can now connect Gmail below.")
    else:
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
    return redirect("integrations:status")


@login_required
def gmail_connect(request):
    redirect_uri = request.build_absolute_uri(reverse("integrations:callback"))
    try:
        url, state = build_auth_url(redirect_uri)
    except GmailNotConfigured as exc:
        messages.error(request, str(exc))
        return redirect("integrations:status")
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
        return redirect("integrations:status")
    code = request.GET.get("code", "")
    if not code:
        messages.error(request, "Google did not return an authorisation code. Gmail was not connected.")
        return redirect("integrations:status")
    try:
        payload, email_address = exchange_code(code, redirect_uri, state=expected_state or None)
    except GmailNotConfigured as exc:
        messages.error(request, str(exc))
        return redirect("integrations:status")
    except Exception:
        logger.exception("Gmail OAuth code exchange failed")
        messages.error(request, "Connecting Gmail failed. Please try again.")
        return redirect("integrations:status")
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
    return redirect("integrations:messages")


@login_required
@require_POST
def gmail_disconnect(request):
    connection = getattr(request.user, "gmail_connection", None)
    if connection:
        # Best-effort token revocation; local credentials are dropped regardless.
        try:
            import urllib.parse
            import urllib.request

            payload = decrypt_credentials(connection.encrypted_credentials)
            token = payload.get("refresh_token") or payload.get("token")
            if token:
                data = urllib.parse.urlencode({"token": token}).encode()
                urllib.request.urlopen("https://oauth2.googleapis.com/revoke", data=data, timeout=10)
        except Exception:
            logger.info("Gmail token revocation on disconnect did not complete (local disconnect still applied).")
        connection.disconnect()
        log_action(request.user, "gmail.disconnect", connection)
    messages.success(request, "Gmail disconnected and stored credentials were removed.")
    return redirect("integrations:status")


def _payload_or_redirect(request):
    connection = getattr(request.user, "gmail_connection", None)
    if not connection or connection.status != GmailConnection.Status.CONNECTED or not connection.encrypted_credentials:
        messages.error(request, "Connect Gmail first.")
        return None, None, redirect("integrations:status")
    payload = decrypt_credentials(connection.encrypted_credentials)
    if not payload:
        connection.status = GmailConnection.Status.EXPIRED
        connection.save(update_fields=["status"])
        messages.error(request, "Stored Gmail credentials could not be read. Please reconnect Gmail.")
        return None, None, redirect("integrations:status")
    # Refresh an expired access token (and persist it) or mark EXPIRED.
    try:
        refreshed_payload, was_refreshed = refresh_payload(payload)
    except Exception:
        logger.info("Gmail token refresh failed for user %s", request.user.pk)
        connection.status = GmailConnection.Status.EXPIRED
        connection.save(update_fields=["status"])
        messages.error(request, "Your Gmail connection has expired or was revoked. Please reconnect Gmail.")
        return None, None, redirect("integrations:status")
    if was_refreshed:
        connection.encrypted_credentials = encrypt_credentials(refreshed_payload)
        connection.save(update_fields=["encrypted_credentials"])
        payload = refreshed_payload
    return connection, payload, None


@login_required
def gmail_messages(request):
    connection, payload, early = _payload_or_redirect(request)
    if early:
        return early
    query = request.GET.get("q", "")
    try:
        found = list_messages(payload, query=query, max_results=20)
    except GmailNotConfigured as exc:
        messages.error(request, str(exc))
        return redirect("integrations:status")
    except Exception:
        logger.exception("Gmail message listing failed")
        messages.error(request, "Could not list Gmail messages. Your connection may have expired — try reconnecting.")
        connection.status = GmailConnection.Status.EXPIRED
        connection.save(update_fields=["status"])
        return redirect("integrations:status")
    connection.last_sync_at = timezone.now()
    connection.save(update_fields=["last_sync_at"])
    already = set(connection.imports.values_list("gmail_message_id", flat=True))
    return render(request, "integrations/gmail_messages.html", {
        "messages": found, "q": query, "connection": connection, "already_imported": already,
    })


@login_required
@require_POST
def gmail_import_selected(request):
    connection, payload, early = _payload_or_redirect(request)
    if early:
        return early
    selected = request.POST.getlist("message_ids")
    imported = 0
    skipped = 0
    for message_id in selected:
        try:
            message = fetch_message(payload, message_id)
            _item, created = import_message(request.user, connection, message)
        except Exception:
            logger.exception("Gmail import failed for one message")
            skipped += 1
            continue
        if created:
            imported += 1
        else:
            skipped += 1
    log_action(request.user, "gmail.import", connection, {"imported": imported, "skipped": skipped})
    if imported:
        messages.success(request, f"Imported {imported} message(s) into your Evidence Inbox. Open each one to review it before anything is confirmed.")
    if skipped:
        messages.warning(request, f"{skipped} message(s) were already imported or failed and were skipped.")
    return redirect("evidence:list")
