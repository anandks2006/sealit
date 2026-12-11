from django.contrib import admin

from .models import AuditEvent


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ("action", "user", "object_type", "object_id", "created_at")
    readonly_fields = ("user", "action", "object_type", "object_id", "metadata", "created_at")
