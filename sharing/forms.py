from django import forms

from passports.sections import SECTIONS


class ShareLinkForm(forms.Form):
    product = forms.ModelChoiceField(queryset=None)
    sections = forms.MultipleChoiceField(
        choices=SECTIONS, widget=forms.CheckboxSelectMultiple,
        help_text="Recipients see only the sections you select.",
    )
    documents = forms.MultipleChoiceField(
        required=False, choices=[],
        help_text="Documents are opt-in, one file at a time. Sharing a passport never exposes everything attached.",
    )
    password = forms.CharField(required=False, widget=forms.PasswordInput, label="Optional link password")
    expires_in_days = forms.IntegerField(required=False, min_value=1, label="Expires after (days, optional)")
    max_views = forms.IntegerField(required=False, min_value=1, label="Max views (optional)")

    def __init__(self, *args, owner=None, product=None, **kwargs):
        super().__init__(*args, **kwargs)
        if owner is not None:
            self.fields["product"].queryset = owner.products.all()
        if product is not None:
            self.fields["product"].initial = product.pk
            # Document choices for the preselected product.
            from evidence.models import EvidenceAttachment

            attachments = EvidenceAttachment.objects.filter(
                evidence_item__owner=owner, evidence_item__associations__product=product
            ).distinct()
            self.fields["documents"].choices = [(a.pk, f"{a.evidence_item.title or 'Evidence'} — {a.file_name}") for a in attachments]


class RegisteredShareForm(forms.Form):
    product = forms.ModelChoiceField(queryset=None)
    recipient_email = forms.EmailField(help_text="Must be a registered Sealit account.")
    sections = forms.MultipleChoiceField(choices=SECTIONS, widget=forms.CheckboxSelectMultiple)
    documents = forms.MultipleChoiceField(required=False, choices=[])

    def __init__(self, *args, owner=None, product=None, **kwargs):
        super().__init__(*args, **kwargs)
        if owner is not None:
            self.fields["product"].queryset = owner.products.all()
