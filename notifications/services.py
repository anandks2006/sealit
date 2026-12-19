"""Notification creation + idempotent reminder generation (PRD 4.13).

Run via: python manage.py generate_reminders   (schedule with cron/Task Scheduler)
"""
import json
import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db import IntegrityError, models
from django.utils import timezone

from .models import Notification

logger = logging.getLogger(__name__)


def notify(user, notification_type, title, message="", related=None, dedup_key=""):
    """Create a notification once per dedup_key per user. Delivery failures
    (email) never corrupt the underlying record (NOTIF-04)."""
    related_type = related.__class__.__name__ if related is not None else ""
    related_id = str(getattr(related, "pk", "") or "") if related is not None else ""
    if dedup_key and Notification.objects.filter(user=user, dedup_key=dedup_key).exists():
        return None, False
    try:
        notification = Notification.objects.create(
            user=user,
            notification_type=notification_type,
            title=title,
            message=message,
            related_object_type=related_type,
            related_object_id=related_id,
            dedup_key=dedup_key,
        )
    except IntegrityError:
        return None, False
    if notification.due_date is None or notification.due_date <= timezone.localdate():
        send_notification_email(notification)
        try:
            send_webpush(notification)
        except Exception:
            logger.exception("Web push failed for notification %s", notification.pk)
    return notification, True


def _vapid_private_pem():
    raw = getattr(settings, "SEALIT_VAPID_PRIVATE_KEY", "") or ""
    return raw.replace("\\n", "\n") if "\\n" in raw else raw


def send_webpush(notification):
    """Best-effort browser push to all the user's subscriptions.

    No-ops when VAPID keys aren't configured. Dead endpoints (404/410 from
    the push service) are pruned. Returns deliveries attempted successfully.
    """
    public_key = getattr(settings, "SEALIT_VAPID_PUBLIC_KEY", "")
    private_pem = _vapid_private_pem()
    if not public_key or not private_pem:
        return 0
    try:
        from pywebpush import WebPushException, webpush
    except ImportError:
        return 0
    sent = 0
    for sub in notification.user.push_subscriptions.all():
        try:
            webpush(
                subscription_info={
                    "endpoint": sub.endpoint,
                    "keys": {"p256dh": sub.p256dh, "auth": sub.auth},
                },
                data=json.dumps({
                    "title": notification.title,
                    "body": notification.message or notification.title,
                    "url": "/notifications",
                }),
                vapid_private_key=private_pem,
                vapid_claims={"sub": getattr(settings, "SEALIT_VAPID_SUBJECT", "mailto:sealit@localhost")},
                timeout=10,
            )
            sent += 1
        except WebPushException as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status in (404, 410):
                sub.delete()
            logger.warning("Web push to %s failed (%s)", sub.pk, status or exc)
        except Exception:
            logger.warning("Web push to %s failed", sub.pk, exc_info=True)
    return sent


EMAIL_MAX_ATTEMPTS = 5
RETURN_REMINDER_DAYS = 3
EMAIL_TYPES = (
    Notification.Type.WARRANTY_EXPIRING,
    Notification.Type.WARRANTY_EXPIRED,
    Notification.Type.MAINTENANCE,
    Notification.Type.RETURN_WINDOW,
    Notification.Type.CLAIM_FOLLOWUP,
    Notification.Type.LENT,
    Notification.Type.REGISTRATION,
    Notification.Type.CUSTOM,
)


def send_notification_email(notification):
    """Email one notification and record the outcome. Never raises: a failure
    leaves the in-app notification intact and is retried by deliver_pending_emails."""
    user = notification.user
    if notification.emailed_at or not user.email_notifications or notification.notification_type not in EMAIL_TYPES:
        return False
    base = (getattr(settings, "SEALIT_BASE_URL", "") or "").rstrip("/")
    body = notification.message or notification.title
    if base:
        body += f"\n\nOpen Sealit: {base}/notifications"
    notification.email_attempts += 1
    try:
        send_mail(f"[Sealit] {notification.title}", body, None, [user.email], fail_silently=False)
    except Exception as exc:
        logger.exception("Reminder email failed for user %s (will retry)", user.pk)
        notification.email_error = str(exc)[:300]
        sent = False
    else:
        notification.emailed_at, notification.email_error = timezone.now(), ""
        sent = True
    notification.save(update_fields=["emailed_at", "email_attempts", "email_error"])
    return sent


def deliver_pending_emails():
    """Send emails that failed earlier or whose due date has now arrived. Returns count sent."""
    from datetime import timedelta

    today = timezone.localdate()
    pending = Notification.objects.filter(
        emailed_at__isnull=True, email_attempts__lt=EMAIL_MAX_ATTEMPTS,
        notification_type__in=EMAIL_TYPES, user__is_active=True, user__email_notifications=True,
        created_at__gte=timezone.now() - timedelta(days=60),
    ).filter(models.Q(due_date__isnull=True) | models.Q(due_date__lte=today)).select_related("user")
    return sum(send_notification_email(n) for n in pending)


def generate_reminders(user=None):
    """Evaluate expiry + pending-review reminders. Idempotent by dedup_key."""
    from evidence.models import EvidenceItem, ProcessingStatus
    from warranties.models import Warranty, WarrantyStatus

    today = timezone.localdate()
    users_qs = [user] if user is not None else list(__import__("django.contrib.auth", fromlist=["get_user_model"]).get_user_model().objects.filter(is_active=True))
    created = 0
    for current_user in users_qs:
        warranties = Warranty.objects.filter(product__owner=current_user).select_related("product").prefetch_related("claims")
        for warranty in warranties:
            status = warranty.computed_status(today)
            if status == WarrantyStatus.EXPIRING_SOON:
                days = warranty.remaining_days(today) or 0
                if days <= (current_user.warranty_reminder_days or 30):
                    _n, was_created = notify(
                        current_user,
                        Notification.Type.WARRANTY_EXPIRING,
                        f"Warranty expiring soon: {warranty.product.name}",
                        f"{warranty.provider or 'Coverage'} for {warranty.product.name} ends on {warranty.end_date} ({days} day(s) left).",
                        related=warranty,
                        dedup_key=f"warranty-expiring:{warranty.pk}:{warranty.end_date}",
                    )
                    created += int(was_created)
            elif status == WarrantyStatus.EXPIRED:
                _n, was_created = notify(
                    current_user,
                    Notification.Type.WARRANTY_EXPIRED,
                    f"Warranty expired: {warranty.product.name}",
                    f"{warranty.provider or 'Coverage'} for {warranty.product.name} ended on {warranty.end_date}.",
                    related=warranty,
                    dedup_key=f"warranty-expired:{warranty.pk}:{warranty.end_date}",
                )
                created += int(was_created)
        from datetime import timedelta

        # Warranty registration deadlines (unregistered + deadline within a week).
        for warranty in warranties:
            if warranty.registered_at or not warranty.registration_deadline:
                continue
            if warranty.registration_deadline > today + timedelta(days=7):
                continue
            days = (warranty.registration_deadline - today).days
            _n, was_created = notify(
                current_user, Notification.Type.REGISTRATION,
                f"Register your warranty: {warranty.product.name}",
                f"{warranty.provider or 'Your provider'} requires registration by {warranty.registration_deadline} "
                f"({days} day(s) left) or coverage may be reduced."
                + (f" Register: {warranty.registration_url}" if warranty.registration_url else ""),
                related=warranty,
                dedup_key=f"registration:{warranty.pk}:{warranty.registration_deadline}",
            )
            created += int(was_created)
        from purchases.models import Purchase

        closing = Purchase.objects.filter(owner=current_user, return_by__gte=today,
                                          return_by__lte=today + timedelta(days=RETURN_REMINDER_DAYS))
        for purchase in closing:
            days = (purchase.return_by - today).days
            _n, was_created = notify(
                current_user, Notification.Type.RETURN_WINDOW,
                f"Return window closing: {purchase.retailer_name or 'purchase'}",
                f"You can return items from {purchase.retailer_name or 'this purchase'}"
                f"{f' (invoice {purchase.invoice_number})' if purchase.invoice_number else ''} "
                f"until {purchase.return_by} ({days} day(s) left).",
                related=purchase, dedup_key=f"return-window:{purchase.pk}:{purchase.return_by}",
            )
            created += int(was_created)
        from servicing.models import MaintenanceTask

        for task in MaintenanceTask.objects.filter(product__owner=current_user, product__current_status="ACTIVE",
                                                   next_due__lte=today + timedelta(days=RETURN_REMINDER_DAYS)).select_related("product"):
            _n, was_created = notify(
                current_user, Notification.Type.MAINTENANCE, f"{task.title}: {task.product.name}",
                f"Due {task.next_due}. Mark it done on the product page to schedule the next one.",
                related=task, dedup_key=f"maintenance:{task.pk}:{task.next_due}",
            )
            created += int(was_created)
        # Lent items coming due / overdue (deduped per product+due date).
        for product in current_user.products.filter(
            lent_return_due__isnull=False, lent_return_due__lte=today + timedelta(days=RETURN_REMINDER_DAYS)
        ).exclude(lent_to="").exclude(current_status="ARCHIVED"):
            overdue = product.lent_return_due < today
            _n, was_created = notify(
                current_user, Notification.Type.LENT,
                f"{'Overdue return' if overdue else 'Return due'}: {product.name}",
                f"\"{product.name}\" is lent to {product.lent_to}"
                + (f", due back {product.lent_return_due} ({(today - product.lent_return_due).days} day(s) overdue)."
                   if overdue else f", due back {product.lent_return_due}."),
                related=product, dedup_key=f"lent:{product.pk}:{product.lent_return_due}:{product.lent_to}",
            )
            created += int(was_created)
        from warranties.models import WarrantyClaim

        for claim in WarrantyClaim.objects.filter(
                product__owner=current_user, status__in=("SUBMITTED", "IN_PROGRESS"), follow_up_on__lte=today).select_related("product"):
            _n, was_created = notify(
                current_user, Notification.Type.CLAIM_FOLLOWUP,
                f"Follow up on your claim: {claim.product.name}",
                f"Claim {claim.claim_reference or '#' + str(claim.pk)} has been open since {claim.submitted_at:%Y-%m-%d}. "
                "Contact the provider and log what they said on the claim page.",
                related=claim, dedup_key=f"claim-followup:{claim.pk}:{claim.follow_up_on}",
            )
            created += int(was_created)
        pending = EvidenceItem.objects.filter(owner=current_user, processing_status=ProcessingStatus.NEEDS_REVIEW)
        for item in pending:
            _n, was_created = notify(
                current_user,
                Notification.Type.EVIDENCE_REVIEW,
                "Evidence awaiting review",
                f"“{item.title or 'Evidence'}” was processed and is waiting for your review.",
                related=item,
                dedup_key=f"evidence-review:{item.pk}",
            )
            created += int(was_created)
    deliver_pending_emails()  # retries + reminders whose due date has arrived
    return created
