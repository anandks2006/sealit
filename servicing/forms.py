from django import forms

from warranties.models import WarrantyClaim

from .models import ServiceRecord


class ServiceRecordForm(forms.ModelForm):
    class Meta:
        model = ServiceRecord
        fields = [
            "product", "service_type", "service_date", "provider", "service_centre",
            "problem_description", "diagnosis", "work_performed", "parts_replaced",
            "cost", "currency", "warranty_claim", "notes",
        ]
        widgets = {"service_date": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, owner=None, product=None, **kwargs):
        super().__init__(*args, **kwargs)
        if owner is not None:
            self.fields["product"].queryset = owner.products.all()
            self.fields["warranty_claim"].queryset = WarrantyClaim.objects.filter(product__owner=owner)
        if product is not None:
            self.fields["product"].initial = product
            self.fields["product"].disabled = True
            self.fields["warranty_claim"].queryset = self.fields["warranty_claim"].queryset.filter(product=product)
        self.fields["warranty_claim"].required = False
