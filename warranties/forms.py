from django import forms

from .models import Warranty, WarrantyClaim


class WarrantyForm(forms.ModelForm):
    class Meta:
        model = Warranty
        fields = [
            "product", "provider", "coverage_type", "reference_number",
            "start_date", "end_date", "terms", "exclusions", "claim_contact",
            "status", "notes",
        ]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, owner=None, **kwargs):
        super().__init__(*args, **kwargs)
        if owner is not None:
            self.fields["product"].queryset = owner.products.all()
        # Only CANCELLED is manually settable; other statuses are calculated
        # from the dates and claim state on save (PRD 4.7).
        self.fields["status"].choices = [
            ("", "Calculated automatically"),
            ("CANCELLED", "Cancelled"),
        ]
        self.fields["status"].required = False
        self.fields["status"].help_text = "Leave blank: status is calculated from dates and claims."


class WarrantyClaimForm(forms.ModelForm):
    class Meta:
        model = WarrantyClaim
        fields = ["claim_reference", "submitted_at", "description", "status", "resolution"]
        widgets = {"submitted_at": forms.DateTimeInput(attrs={"type": "datetime-local"})}
