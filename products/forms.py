from django import forms

from catalog.models import ProductCategory

from .models import Product, ProductEvent, ProductIdentifier


class ProductForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = [
            "name", "brand", "model", "manufacturer", "model_number",
            "category", "description", "image", "acquisition_type", "acquisition_date",
        ]
        widgets = {
            "acquisition_date": forms.DateInput(attrs={"type": "date"}),
            # No capture= here either: the picker offers camera/gallery/files.
            "image": forms.FileInput(attrs={"accept": "image/*"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = ProductCategory.objects.order_by("name")
        self.fields["category"].required = False


class IdentifierForm(forms.ModelForm):
    class Meta:
        model = ProductIdentifier
        fields = ["identifier_type", "identifier_value"]


class ProductEventForm(forms.ModelForm):
    class Meta:
        model = ProductEvent
        fields = ["event_type", "event_date", "description"]
        widgets = {"event_date": forms.DateInput(attrs={"type": "date"})}
