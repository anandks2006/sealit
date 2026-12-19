from django.conf import settings
from django.db import models

from .crypto import decrypt_text, encrypt_text


class GoogleAppConfig(models.Model):
    """Singleton holding the Sealit app's Google OAuth client credentials.

    The client secret is stored Fernet-encrypted (never in plaintext files
    or settings). Staff manage it from the Gmail settings page or Django
    admin (write-only secret field). GOOGLE_CLIENT_ID/SECRET env vars
    remain as a fallback for deployments that prefer them.
    """

    client_id = models.CharField(max_length=255, blank=True)
    encrypted_client_secret = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        self.pk = 1  # singleton row
        super().save(*args, **kwargs)

    def __str__(self):
        return "Google OAuth app configuration"

    def get_client_secret(self):
        return decrypt_text(self.encrypted_client_secret)

    def set_client_secret(self, raw):
        self.encrypted_client_secret = encrypt_text(raw) if raw else ""

    @classmethod
    def get_solo(cls):
        obj, _created = cls.objects.get_or_create(pk=1)
        return obj

    @property
    def is_configured(self):
        return bool(self.client_id and self.get_client_secret())


class GmailConnection(models.Model):
    class Status(models.TextChoices):
        CONNECTED = "CONNECTED", "Connected"
        DISCONNECTED = "DISCONNECTED", "Disconnected"
        EXPIRED = "EXPIRED", "Credentials expired — reconnect"
        REVOKED = "REVOKED", "Revoked"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="gmail_connection"
    )
    email_address = models.EmailField(blank=True)
    # Fernet-encrypted JSON credentials. Never exposed in API/UI (PRD 5.18, 7.4).
    encrypted_credentials = models.TextField(blank=True)
    scopes = models.TextField(blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DISCONNECTED, db_index=True)
    connected_at = models.DateTimeField(null=True, blank=True)
    last_sync_at = models.DateTimeField(null=True, blank=True)
    # Autopilot: scheduled sweep imports NEW matching mail into the Evidence
    # Inbox only (never auto-confirmed — human review still required).
    auto_import_enabled = models.BooleanField(default=False)
    auto_import_query = models.CharField(
        max_length=300, blank=True,
        default='invoice OR receipt OR "order confirmation"',
    )
    last_auto_import_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Gmail({self.email_address or self.user.email}) [{self.status}]"

    def disconnect(self):
        self.encrypted_credentials = ""
        self.status = self.Status.DISCONNECTED
        self.save(update_fields=["encrypted_credentials", "status"])


class EmailImport(models.Model):
    gmail_connection = models.ForeignKey(
        GmailConnection, on_delete=models.CASCADE, related_name="imports"
    )
    gmail_message_id = models.CharField(max_length=255)
    evidence_item = models.OneToOneField(
        "evidence.EvidenceItem", on_delete=models.CASCADE, null=True, blank=True, related_name="gmail_import"
    )
    imported_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=32, default="IMPORTED")

    class Meta:
        ordering = ["-imported_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["gmail_connection", "gmail_message_id"],
                name="uniq_gmail_message_per_connection",
            )
        ]

    def __str__(self):
        return f"Gmail message {self.gmail_message_id}"
