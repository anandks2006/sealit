"""Gmail OAuth + import service (PRD 4.14).

Everything Google-related is lazy-imported. When the operator has not
configured GOOGLE_CLIENT_ID/SECRET (or the optional client libraries are
not installed), callers get GmailNotConfigured and the rest of Sealit is
unaffected. Tokens are encrypted before storage and never logged or sent
to the frontend.
"""
import base64
import hashlib
import logging
import uuid
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction

logger = logging.getLogger(__name__)

# Read-only, minimum practical scope.
GMAIL_SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]

# OpenID Connect scopes for "Sign in with Google" (authentication only —
# no mailbox access; Gmail data access is the separate connect flow above).
LOGIN_SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
]


class GmailNotConfigured(Exception):
    pass


def app_credentials():
    """Resolve the app OAuth client (id, secret): encrypted DB config first
    (set by staff in the UI/admin), env vars as fallback. ("", "") if none."""
    try:
        from .models import GoogleAppConfig

        config = GoogleAppConfig.get_solo()
        if config.client_id and config.get_client_secret():
            return config.client_id, config.get_client_secret()
    except Exception:
        pass  # DB not migrated yet etc. — fall through to env
    return (
        getattr(settings, "GOOGLE_CLIENT_ID", "") or "",
        getattr(settings, "GOOGLE_CLIENT_SECRET", "") or "",
    )


def is_configured():
    client_id, client_secret = app_credentials()
    return bool(client_id and client_secret)


def _require_configured():
    if not is_configured():
        raise GmailNotConfigured(
            "Gmail is not configured on this Sealit instance. A staff user can "
            "save the Google OAuth client credentials on the Gmail settings page "
            "(stored encrypted), or set GOOGLE_CLIENT_ID/GOOGLE_CLIENT_SECRET "
            "in the environment (see docs/GMAIL_INTEGRATION.md). "
            "The rest of Sealit works without Gmail."
        )


def _flow(redirect_uri, state=None, scopes=None):
    try:
        from google_auth_oauthlib.flow import Flow
    except ImportError as exc:
        raise GmailNotConfigured(
            "Google client libraries are not installed. Install requirements-gmail.txt."
        ) from exc
    _require_configured()
    client_id, client_secret = app_credentials()
    client_config = {
        "installed": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
        }
    }
    kwargs = {}
    if state:
        kwargs["state"] = state
    return Flow.from_client_config(
        client_config, scopes=scopes or GMAIL_SCOPES, redirect_uri=redirect_uri, **kwargs
    )


def build_auth_url(redirect_uri):
    """Returns (authorization_url, state). Store the state in the session and
    verify it on callback — this binds the OAuth round-trip to the browser
    session that started it (CSRF protection for the connect flow)."""
    flow = _flow(redirect_uri)
    url, state = flow.authorization_url(
        access_type="offline", prompt="consent", include_granted_scopes="true"
    )
    return url, state


def build_login_url(redirect_uri):
    """'Sign in with Google' authorization URL. Returns (url, state).

    prompt=select_account always shows Google's account chooser — the
    familiar tap → pick account → you're in flow.
    """
    flow = _flow(redirect_uri, scopes=LOGIN_SCOPES)
    url, state = flow.authorization_url(prompt="select_account")
    return url, state


def exchange_login_code(code, redirect_uri, state=None):
    """Exchange a sign-in code and return verified OIDC claims (dict with
    sub/email/name/email_verified). Raises on any verification failure."""
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token as google_id_token

    flow = _flow(redirect_uri, state=state, scopes=LOGIN_SCOPES)
    flow.fetch_token(code=code)
    creds = flow.credentials
    client_id, _secret = app_credentials()
    claims = google_id_token.verify_oauth2_id_token(
        creds.id_token, google_requests.Request(), client_id
    )
    return claims


def exchange_code(code, redirect_uri, state=None):
    flow = _flow(redirect_uri, state=state)
    flow.fetch_token(code=code)
    creds = flow.credentials
    payload = {
        "token": creds.token,
        "refresh_token": creds.refresh_token,
        "token_uri": creds.token_uri,
        "client_id": creds.client_id,
        "client_secret": creds.client_secret,
        "scopes": list(creds.scopes or []),
        "expiry": creds.expiry.isoformat() if getattr(creds, "expiry", None) else "",
    }
    email_address = ""
    try:
        from googleapiclient.discovery import build

        service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        profile = service.users().getProfile(userId="me").execute()
        email_address = profile.get("emailAddress", "")
    except Exception:
        logger.info("Could not fetch Gmail profile email after OAuth (continuing).")
    return payload, email_address


def _credentials_from_payload(payload):
    from google.oauth2.credentials import Credentials

    return Credentials(
        token=payload.get("token"),
        refresh_token=payload.get("refresh_token"),
        token_uri=payload.get("token_uri", "https://oauth2.googleapis.com/token"),
        client_id=payload.get("client_id"),
        client_secret=payload.get("client_secret"),
        scopes=payload.get("scopes") or GMAIL_SCOPES,
    )


def refresh_payload(payload):
    """Refresh an expired access token using the stored refresh token.

    Returns (possibly_updated_payload, refreshed_bool). Raises on genuinely
    invalid/revoked credentials so callers can mark the connection EXPIRED.
    """
    creds = _credentials_from_payload(payload)
    if not creds.expired or not creds.refresh_token:
        return payload, False
    from google.auth.transport.requests import Request

    creds.refresh(Request())
    updated = dict(payload)
    updated["token"] = creds.token
    if getattr(creds, "expiry", None):
        updated["expiry"] = creds.expiry.isoformat()
    return updated, True


def _gmail_service(payload):
    from googleapiclient.discovery import build

    return build(
        "gmail", "v1", credentials=_credentials_from_payload(payload), cache_discovery=False
    )


def _decode_b64(data):
    if not data:
        return b""
    return base64.urlsafe_b64decode(data.encode("utf-8") + b"=" * (-len(data) % 4))


def _parse_message(raw):
    """Normalise a Gmail API message resource into an importable dict."""
    payload = raw.get("payload", {}) or {}
    headers = {h.get("name", "").lower(): h.get("value", "") for h in payload.get("headers", [])}
    body_parts = []
    html_parts = []
    attachments = []

    def walk(part):
        mime = part.get("mimeType", "")
        body = part.get("body", {}) or {}
        if part.get("filename"):
            attachments.append({
                "filename": part["filename"],
                "mime_type": mime,
                "data": _decode_b64(body.get("data", "")),
                # Real Gmail messages usually carry attachments by id, not inline.
                "attachment_id": body.get("attachmentId", ""),
                "size": body.get("size", 0),
            })
        elif mime == "text/plain" and body.get("data"):
            body_parts.append(_decode_b64(body["data"]).decode("utf-8", errors="replace"))
        elif mime == "text/html" and body.get("data"):
            html_parts.append(_decode_b64(body["data"]).decode("utf-8", errors="replace"))
        for sub in part.get("parts", []) or []:
            walk(sub)

    walk(payload)
    return {
        "id": raw.get("id", ""),
        "subject": headers.get("subject", ""),
        "from": headers.get("from", ""),
        "snippet": raw.get("snippet", ""),
        "body_text": "\n".join(body_parts),
        "body_html": "\n".join(html_parts),
        "attachments": attachments,
    }


# Used when the user gives no search: receipts and order mails from the last year.
DEFAULT_QUERY = '(receipt OR invoice OR "order confirmation" OR "your order" OR warranty) newer_than:1y'


def list_messages(payload, query="", max_results=20):
    _require_configured()
    service = _gmail_service(payload)
    listing = service.users().messages().list(
        userId="me", q=query or DEFAULT_QUERY, maxResults=max_results).execute()
    messages = []
    for stub in listing.get("messages", []):
        raw = service.users().messages().get(userId="me", id=stub["id"], format="full").execute()
        messages.append(_parse_message(raw))
    return messages


def fetch_message(payload, message_id):
    _require_configured()
    service = _gmail_service(payload)
    raw = service.users().messages().get(userId="me", id=message_id, format="full").execute()
    message = _parse_message(raw)
    _download_attachments(service, message_id, message)
    return message


def _download_attachments(service, message_id, message):
    """Fetch attachment bytes referenced by id (only allowed types and sizes)."""
    allowed = getattr(settings, "SEALIT_ALLOWED_EXTENSIONS", [])
    limit = getattr(settings, "SEALIT_MAX_UPLOAD_BYTES", 10 * 1024 * 1024)
    for attachment in message["attachments"]:
        if attachment["data"] or not attachment.get("attachment_id"):
            continue
        if Path(attachment["filename"]).suffix.lower() not in allowed or attachment.get("size", 0) > limit:
            continue
        got = service.users().messages().attachments().get(
            userId="me", messageId=message_id, id=attachment["attachment_id"]).execute()
        attachment["data"] = _decode_b64(got.get("data", ""))


def _email_text(message):
    """Plain body, else the HTML as text; schema.org order data is prepended as
    labelled lines so the normal extractor reads it exactly (no OCR involved)."""
    from ocr_engine.structured import html_to_text, jsonld_fields

    html = message.get("body_html", "")
    text = message.get("body_text", "") or (html_to_text(html) if html else "") or message.get("snippet", "")
    data, _ = jsonld_fields(html)
    labels = {"order_number": "Order number", "purchase_date": "Order date", "currency": "Currency", "total": "Total"}
    lines = [f"{label}: {data[key]}" for key, label in labels.items() if key in data]
    if data.get("retailer"):
        lines.insert(0, data["retailer"])
    return "\n".join(lines + [text]) if lines else text


def run_auto_import(connection, limit=25):
    """Sweep: import NEW messages matching the connection's saved search
    into the Evidence Inbox. Returns {imported, skipped, error?}.

    Deduped by EmailImport uniqueness + attachment checksums (import_message),
    so re-running is safe. Items land as RECEIVED evidence — a human still
    reviews/confirms everything (no auto-confirmation, ever).
    """
    from django.utils import timezone

    from audit.services import log_action

    from .crypto import decrypt_credentials, encrypt_credentials
    from .models import GmailConnection

    if not connection.auto_import_enabled:
        return {"imported": 0, "skipped": 0, "reason": "disabled"}
    if connection.status != GmailConnection.Status.CONNECTED or not connection.encrypted_credentials:
        return {"imported": 0, "skipped": 0, "reason": "not connected"}
    payload = decrypt_credentials(connection.encrypted_credentials)
    if not payload:
        connection.status = GmailConnection.Status.EXPIRED
        connection.save(update_fields=["status"])
        return {"imported": 0, "skipped": 0, "reason": "credentials unreadable"}
    try:
        refreshed, was_refreshed = refresh_payload(payload)
    except Exception:
        connection.status = GmailConnection.Status.EXPIRED
        connection.save(update_fields=["status"])
        return {"imported": 0, "skipped": 0, "reason": "refresh failed (expired/revoked)"}
    if was_refreshed:
        connection.encrypted_credentials = encrypt_credentials(refreshed)
        payload = refreshed
    try:
        messages = list_messages(payload, query=connection.auto_import_query, max_results=limit)
    except Exception:
        return {"imported": 0, "skipped": 0, "reason": "list failed"}
    imported = skipped = 0
    for message in messages:
        _item, created = import_message(connection.user, connection, message)
        imported += int(created)
        skipped += int(not created)
    connection.last_auto_import_at = timezone.now()
    connection.last_sync_at = connection.last_auto_import_at
    connection.save(update_fields=["encrypted_credentials", "last_auto_import_at", "last_sync_at"])
    log_action(connection.user, "gmail.auto_import", connection, {"imported": imported, "skipped": skipped})
    return {"imported": imported, "skipped": skipped, "reason": ""}


def import_message(user, connection, message):
    """Import one normalised message into the Evidence Inbox (idempotent).

    Returns (evidence_item, created). Duplicate Gmail ids for the same
    connection return the existing evidence instead of a second copy.
    """
    from evidence.models import EvidenceAttachment, EvidenceItem, ProcessingStatus
    from evidence.services import sha256_hex
    from integrations.models import EmailImport

    message_id = str(message.get("id") or "")
    if not message_id:
        raise ValueError("Message has no Gmail id.")

    existing = EmailImport.objects.filter(gmail_connection=connection, gmail_message_id=message_id).first()
    if existing and existing.evidence_item_id:
        return existing.evidence_item, False

    title = message.get("subject") or f"Gmail message {message_id}"
    with transaction.atomic():
        item = EvidenceItem.objects.create(
            owner=user,
            source_type="GMAIL",
            source_reference=message_id,
            evidence_type="ORDER_CONFIRMATION",
            title=title[:255],
            raw_text=_email_text(message),
            processing_status=ProcessingStatus.RECEIVED,
        )
        try:
            EmailImport.objects.create(
                gmail_connection=connection, gmail_message_id=message_id, evidence_item=item
            )
        except IntegrityError:
            # Lost a race: return the winner's evidence.
            item.delete()
            winner = EmailImport.objects.get(gmail_connection=connection, gmail_message_id=message_id)
            return winner.evidence_item, False

        from evidence.scanner import scan_bytes

        for attachment in message.get("attachments", []) or []:
            filename = Path(attachment.get("filename") or "attachment").name
            if not attachment.get("data"):
                continue  # never downloaded (disallowed type / too large)
            # Extension allow-list mirrors manual upload policy.
            ext = Path(filename).suffix.lower()
            if ext not in getattr(settings, "SEALIT_ALLOWED_EXTENSIONS", []):
                continue
            if len(attachment.get("data") or b"") > getattr(settings, "SEALIT_MAX_UPLOAD_BYTES", 10 * 1024 * 1024):
                continue
            scan_status, _detail = scan_bytes(attachment.get("data") or b"", filename)
            if scan_status == "INFECTED":
                logger.warning("Gmail attachment %s flagged by malware scanner; skipped.", filename)
                continue
            row = EvidenceAttachment(
                evidence_item=item,
                file_name=filename,
                content_type=attachment.get("mime_type", ""),
                file_size=len(attachment["data"]),
                checksum=sha256_hex(attachment["data"]),
            )
            row.original_file.save(
                f"evidence/{uuid.uuid4().hex}{ext}", ContentFile(attachment["data"]), save=False
            )
            row.save()
    return item, True
