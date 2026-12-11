import hashlib
import secrets

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import models
from django.utils import timezone


def hash_token(raw_token: str) -> str:
    """Only the SHA-256 hash of a share token is stored (SHARE-02)."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class ShareStatus(models.TextChoices):
    ACTIVE = "ACTIVE", "Active"
    REVOKED = "REVOKED", "Revoked"


class PassportShare(models.Model):
    """Sharing to another registered Sealit user (owner -> recipient)."""

    product = models.ForeignKey("products.Product", on_delete=models.CASCADE, related_name="passport_shares")
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="shares_granted"
    )
    recipient_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True, related_name="shares_received"
    )
    recipient_email = models.EmailField(blank=True)
    permissions = models.JSONField(default=list)  # section keys
    document_ids = models.JSONField(default=list)  # EvidenceAttachment ids explicitly allowed
    status = models.CharField(max_length=16, choices=ShareStatus.choices, default=ShareStatus.ACTIVE, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Share of {self.product}"

    def revoke(self):
        self.status = ShareStatus.REVOKED
        self.revoked_at = timezone.now()
        self.save(update_fields=["status", "revoked_at"])

    @property
    def is_active(self):
        return self.status == ShareStatus.ACTIVE


class ShareLink(models.Model):
    """Controlled public link: high-entropy token, hash-stored, revocable,
    expirable, optionally password-protected and view-limited (PRD 4.11)."""

    product = models.ForeignKey("products.Product", on_delete=models.CASCADE, related_name="share_links")
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="share_links"
    )
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    permissions = models.JSONField(default=list)
    document_ids = models.JSONField(default=list)
    password_hash = models.CharField(max_length=255, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    max_views = models.PositiveIntegerField(null=True, blank=True)
    view_count = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=16, choices=ShareStatus.choices, default=ShareStatus.ACTIVE, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Share link for {self.product}"

    @classmethod
    def create_for(cls, *, product, owner, permissions, document_ids=None, password=None, expires_at=None, max_views=None):
        raw_token = secrets.token_urlsafe(32)  # cryptographically secure, unguessable
        link = cls.objects.create(
            product=product,
            owner=owner,
            token_hash=hash_token(raw_token),
            permissions=list(permissions),
            document_ids=list(document_ids or []),
            password_hash=make_password(password) if password else "",
            expires_at=expires_at,
            max_views=max_views,
        )
        return link, raw_token

    def check_password(self, raw):
        if not self.password_hash:
            return True
        return check_password(raw, self.password_hash)

    @property
    def is_expired(self):
        return bool(self.expires_at and timezone.now() > self.expires_at)

    @property
    def is_revoked(self):
        return self.status == ShareStatus.REVOKED

    @property
    def views_exhausted(self):
        return bool(self.max_views is not None and self.view_count >= self.max_views)

    @property
    def is_accessible(self):
        return not (self.is_revoked or self.is_expired or self.views_exhausted)

    def register_view(self):
        """Atomically count one view; False if the link may no longer be viewed.

        One conditional UPDATE, so concurrent requests can never push
        view_count past max_views (a read-modify-write could).
        """
        counted = (
            type(self).objects.filter(pk=self.pk, status=ShareStatus.ACTIVE)
            .filter(models.Q(expires_at__isnull=True) | models.Q(expires_at__gt=timezone.now()))
            .filter(models.Q(max_views__isnull=True) | models.Q(view_count__lt=models.F("max_views")))
            .update(view_count=models.F("view_count") + 1)
        )
        return bool(counted)

    def revoke(self):
        self.status = ShareStatus.REVOKED
        self.revoked_at = timezone.now()
        self.save(update_fields=["status", "revoked_at"])
