from django import forms
from django.forms import inlineformset_factory

from products.models import Product

from .models import Purchase, PurchaseItem


class PurchaseForm(forms.ModelForm):
    class Meta:
        model = Purchase
        fields = [
            "retailer_name", "retailer_address", "invoice_number", "order_number",
            "purchase_date", "currency", "subtotal", "tax", "discount",
            "delivery_charge", "total", "payment_method", "source_type", "notes",
        ]
        widgets = {"purchase_date": forms.DateInput(attrs={"type": "date"})}


class PurchaseItemForm(forms.ModelForm):
    class Meta:
        model = PurchaseItem
        fields = ["description", "quantity", "unit_price", "line_total", "product"]

    def __init__(self, *args, owner=None, **kwargs):
        super().__init__(*args, **kwargs)
        if owner is not None:
            self.fields["product"].queryset = Product.objects.filter(owner=owner)
        self.fields["product"].required = False


def purchase_item_formset(**kwargs):
    return inlineformset_factory(
        Purchase, PurchaseItem, form=PurchaseItemForm, extra=1, can_delete=True, **kwargs
    )
