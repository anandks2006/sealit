from django import forms


class GoogleAppConfigForm(forms.Form):
    """Staff form for the app OAuth client. The secret is write-only:
    it is encrypted on save and never rendered back."""

    client_id = forms.CharField(
        max_length=255,
        label="OAuth Client ID",
        help_text="From your Google Cloud Web OAuth client (ends in .apps.googleusercontent.com).",
    )
    client_secret = forms.CharField(
        required=False,
        label="OAuth Client Secret",
        widget=forms.PasswordInput(render_value=False),
        help_text="Encrypted at rest. Leave blank to keep the currently saved secret.",
    )
