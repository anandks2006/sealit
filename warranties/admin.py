from django.contrib import admin

from .models import Warranty, WarrantyClaim


@admin.register(Warranty)
class WarrantyAdmin(admin.ModelAdmin):
    list_display = ("product", "provider", "coverage_type", "cancelled", "end_date")
    list_filter = ("cancelled", "coverage_type")


admin.site.register(WarrantyClaim)
