from django import forms

from .models import OwnershipEvent


class OwnershipEventForm(forms.ModelForm):
    transfer_product = forms.BooleanField(
        required=False,
        label="Also transfer this product in Sealit to another registered user",
        help_text="They must accept before ownership changes. Until then the product stays yours.",
    )
    transfer_recipient_email = forms.EmailField(
        required=False,
        label="Recipient's Sealit email (for Sealit transfer)",
        help_text="Must already have a Sealit account.",
    )

    class Meta:
        model = OwnershipEvent
        fields = [
            "product", "event_type", "previous_owner_description",
            "new_owner_description", "event_date", "description", "confirmation_status",
        ]
        widgets = {"event_date": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, owner=None, product=None, **kwargs):
        super().__init__(*args, **kwargs)
        if owner is not None:
            self.fields["product"].queryset = owner.products.all()
        if product is not None:
            self.fields["product"].initial = product.pk
            self.fields["product"].disabled = True
        # A user-recorded event cannot upgrade itself to "verified" here.
        self.fields["confirmation_status"].choices = [
            c for c in self.fields["confirmation_status"].choices
            if c[0] != "VERIFIED"
        ]

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("transfer_product") and not cleaned.get("transfer_recipient_email"):
            self.add_error("transfer_recipient_email", "Enter the recipient's Sealit email for a Sealit transfer.")
        return cleaned
