from django.contrib import admin

from .models import Purchase, PurchaseItem


class PurchaseItemInline(admin.TabularInline):
    model = PurchaseItem
    extra = 1


@admin.register(Purchase)
class PurchaseAdmin(admin.ModelAdmin):
    list_display = ("retailer_name", "invoice_number", "purchase_date", "total", "currency", "owner")
    inlines = [PurchaseItemInline]
