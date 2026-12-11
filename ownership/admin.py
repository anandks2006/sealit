from django.contrib import admin

from .models import OwnershipEvent


@admin.register(OwnershipEvent)
class OwnershipEventAdmin(admin.ModelAdmin):
    list_display = ("product", "event_type", "new_owner_description", "event_date")
    list_filter = ("event_type",)
