from django import forms

from .models import EvidenceType, SourceType


class MultipleFileInput(forms.FileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    """Django's documented pattern: the widget yields a list, so clean each file."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleFileInput())
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        clean_one = super().clean
        if isinstance(data, (list, tuple)):
            return [clean_one(d, initial) for d in data if d]
        return [clean_one(data, initial)] if data else []


class EvidenceCreateForm(forms.Form):
    title = forms.CharField(required=False, max_length=255)
    evidence_type = forms.ChoiceField(choices=EvidenceType.choices, initial=EvidenceType.PURCHASE_INVOICE)
    source_type = forms.ChoiceField(choices=SourceType.choices, initial=SourceType.MANUAL_UPLOAD)
    files = MultipleFileField(
        required=False,
        # NOTE: no `capture=` attribute on purpose — tapping this opens the
        # normal system picker (Camera / Gallery / Files — user's choice).
        # Forced camera capture lives only on the dedicated scanner page.
        widget=MultipleFileInput(attrs={
            "multiple": True,
            "accept": "image/*,.pdf,.txt",
        }),
        help_text="PDF, JPEG, PNG, WebP or plain text. The picker lets you choose camera, gallery or files. Originals are preserved privately.",
    )
    raw_text = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"rows": 6}),
        label="Pasted text (SMS / WhatsApp / email text)",
        help_text="Paste SMS text, a WhatsApp message or email body instead of uploading a file.",
    )

    def clean(self):
        cleaned = super().clean()
        files = self.files.getlist("files") if hasattr(self.files, "getlist") else []
        # request.FILES multi handled in view via getlist; keep simple check here
        if not files and not (cleaned.get("raw_text") or "").strip():
            # view re-checks with getlist; this catches the normal path too
            if not self.data.get("raw_text", "").strip():
                self.add_error(None, "Add at least one file or paste some text.")


class ReviewForm(forms.Form):
    evidence_type = forms.ChoiceField(choices=EvidenceType.choices)
    retailer = forms.CharField(required=False, max_length=200)
    invoice_number = forms.CharField(required=False, max_length=120)
    order_number = forms.CharField(required=False, max_length=120)
    purchase_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    currency = forms.CharField(required=False, max_length=3)
    subtotal = forms.CharField(required=False, label="Subtotal")
    tax = forms.CharField(required=False, label="Tax / VAT / GST")
    discount = forms.CharField(required=False)
    delivery_charge = forms.CharField(required=False, label="Delivery charge")
    total = forms.CharField(required=False, label="Total")
    serial_number = forms.CharField(required=False, max_length=255)
    warranty_months = forms.IntegerField(
        required=False, min_value=1, max_value=120, label="Warranty length (months)",
        help_text="Creates a warranty starting on the purchase date. Leave blank if there isn't one.",
    )
    return_days = forms.IntegerField(required=False, min_value=1, max_value=365, label="Return window (days)")
    product = forms.ModelChoiceField(queryset=None, required=False, empty_label="— none —")
    purchase = forms.ModelChoiceField(queryset=None, required=False, empty_label="— none —")
    create_purchase = forms.BooleanField(required=False, label="Create a purchase from these details")
    new_product_name = forms.CharField(
        required=False, max_length=200,
        label="…and register a new product named",
        help_text="Optional. Links the new product to the created purchase's first item.",
    )

    def __init__(self, *args, owner=None, **kwargs):
        super().__init__(*args, **kwargs)
        if owner is not None:
            self.fields["product"].queryset = owner.products.all()
            self.fields["purchase"].queryset = owner.purchases.all()
