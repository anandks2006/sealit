from django.contrib import admin

from .models import Product, ProductEvent, ProductIdentifier


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "brand", "model", "owner", "current_status", "acquisition_date")
    list_filter = ("current_status", "category")
    search_fields = ("name", "brand", "model", "model_number")


admin.site.register(ProductIdentifier)
admin.site.register(ProductEvent)
