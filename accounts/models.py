import hashlib
import secrets

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.utils import timezone

from coreutils.storage import private_storage, profile_photo_upload_to


class UserManager(BaseUserManager):
    def _create_user(self, email, password, **extra):
        if not email:
            raise ValueError("An email address is required.")
        email = self.normalize_email(email)
        user = self.model(email=email, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        if extra.get("is_staff") is not True or extra.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_staff=True and is_superuser=True.")
        return self._create_user(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    """Custom user model from day one (PRD 5.1). Email is the login identifier."""

    email = models.EmailField(unique=True)
    display_name = models.CharField(max_length=150, blank=True)
    profile_photo = models.FileField(
        upload_to=profile_photo_upload_to, storage=private_storage, blank=True
    )
    preferred_currency = models.CharField(max_length=3, default="USD")
    preferred_date_format = models.CharField(
        max_length=20,
        choices=[
            ("YYYY-MM-DD", "2026-12-11 (ISO)"),
            ("DD/MM/YYYY", "11/12/2026"),
            ("MM/DD/YYYY", "12/11/2026"),
        ],
        default="YYYY-MM-DD",
    )
    timezone_name = models.CharField(max_length=64, default="UTC")
    # Notification preferences (PRD NOTIF-01/02)
    email_notifications = models.BooleanField(default=True)
    calendar_token = models.CharField(max_length=64, blank=True, db_index=True)
    warranty_reminder_days = models.PositiveIntegerField(
        default=30, help_text="Remind me this many days before a warranty expires."
    )
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    class Meta:
        ordering = ["email"]

    def __str__(self):
        return self.display_name or self.email

    def get_display_name(self):
        return self.display_name or self.email.split("@")[0]

    def save(self, *args, **kwargs):
        if self.email and not self.is_superuser and not self.display_name:
            pass  # display name stays optional; get_display_name() derives a fallback
        super().save(*args, **kwargs)


class HouseholdMember(models.Model):
    """`owner` lets `member` view and add to the owner's registry (invite -> accept)."""

    class Status(models.TextChoices):
        INVITED = "INVITED", "Invited"
        ACTIVE = "ACTIVE", "Active"

    owner = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="household_members")
    member = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="households_joined")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.INVITED)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["owner", "member"], name="uniq_household_pair"),
                       models.CheckConstraint(condition=~models.Q(owner=models.F("member")), name="household_not_self")]


class ApiToken(models.Model):
    """Personal API tokens for the browser extension and scripts.

    Only the SHA-256 hash is stored; the raw token is shown once at
    creation. Revoking deletes the row (immediate).
    """

    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="api_tokens")
    name = models.CharField(max_length=80, blank=True)
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.name or f"Token {self.pk}"

    @classmethod
    def create_for(cls, user, name=""):
        raw = secrets.token_urlsafe(32)
        token = cls.objects.create(
            user=user, name=(name or "")[:80],
            token_hash=hashlib.sha256(raw.encode("utf-8")).hexdigest())
        return token, raw

    @property
    def masked(self):
        return self.token_hash[:6] + "…"
