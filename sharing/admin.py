from django.contrib import admin

from .models import PassportShare, ShareLink


@admin.register(ShareLink)
class ShareLinkAdmin(admin.ModelAdmin):
    list_display = ("product", "owner", "status", "expires_at", "view_count", "created_at")


@admin.register(PassportShare)
class PassportShareAdmin(admin.ModelAdmin):
    list_display = ("product", "owner", "recipient_email", "status", "created_at")
