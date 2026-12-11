from django.contrib import admin

from .models import ServiceRecord


@admin.register(ServiceRecord)
class ServiceRecordAdmin(admin.ModelAdmin):
    list_display = ("product", "service_type", "service_date", "provider", "cost")
    list_filter = ("service_type",)
