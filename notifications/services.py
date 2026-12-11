"""Notification creation + idempotent reminder generation (PRD 4.13).

Run via: python manage.py generate_reminders   (schedule with cron/Task Scheduler)
"""
import logging

from django.core.mail import send_mail
from django.db import IntegrityError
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
    if user.email_notifications and notification_type in (
        Notification.Type.WARRANTY_EXPIRING,
        Notification.Type.WARRANTY_EXPIRED,
    ):
        try:
            send_mail(
                f"[Sealit] {title}",
                f"{message}\n\nOpen Sealit to see your warranty records.",
                None,
                [user.email],
                fail_silently=False,
            )
        except Exception:
            logger.exception("Reminder email failed for user %s (in-app notification kept)", user.pk)
    return notification, True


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
    return created
