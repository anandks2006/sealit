from django.conf import settings
from django.db import models


class Notification(models.Model):
    class Type(models.TextChoices):
        WARRANTY_EXPIRING = "WARRANTY_EXPIRING", "Warranty expiring soon"
        WARRANTY_EXPIRED = "WARRANTY_EXPIRED", "Warranty expired"
        MAINTENANCE = "MAINTENANCE", "Maintenance reminder"
        RETURN_WINDOW = "RETURN_WINDOW", "Return window closing"
        CLAIM_FOLLOWUP = "CLAIM_FOLLOWUP", "Warranty claim follow-up"
        LENT = "LENT", "Item lent out"
        REGISTRATION = "REGISTRATION", "Warranty registration deadline"
        EVIDENCE_REVIEW = "EVIDENCE_REVIEW", "Evidence awaiting review"
        CUSTOM = "CUSTOM", "Reminder"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications"
    )
    notification_type = models.CharField(max_length=32, choices=Type.choices, default=Type.CUSTOM)
    title = models.CharField(max_length=200)
    message = models.TextField(blank=True)
    related_object_type = models.CharField(max_length=100, blank=True)
    related_object_id = models.CharField(max_length=64, blank=True)
    # Idempotency key: the same scheduled event must not notify twice (PRD NOTIF-03).
    dedup_key = models.CharField(max_length=255, blank=True, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)
    # For user-created reminders (PRD 4.13): when this reminder is due.
    due_date = models.DateField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    # Email delivery state: retried (max EMAIL_MAX_ATTEMPTS) until emailed_at is set.
    emailed_at = models.DateTimeField(null=True, blank=True)
    email_attempts = models.PositiveSmallIntegerField(default=0)
    email_error = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "dedup_key"],
                condition=~models.Q(dedup_key=""),
                name="uniq_notification_dedup_per_user",
            )
        ]

    def __str__(self):
        return self.title

    @property
    def is_read(self):
        return self.read_at is not None


class PushSubscription(models.Model):
    """A browser Web Push subscription (one endpoint per device/browser)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="push_subscriptions"
    )
    endpoint = models.URLField(max_length=1000, unique=True)
    p256dh = models.CharField(max_length=255)
    auth = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Push({self.user.email}) {self.endpoint[:40]}…"
