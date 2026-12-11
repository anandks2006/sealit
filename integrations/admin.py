from django import forms
from django.contrib import admin

from .models import EmailImport, GmailConnection, GoogleAppConfig


class GoogleAppConfigAdminForm(forms.ModelForm):
    client_secret_input = forms.CharField(
        required=False,
        widget=forms.PasswordInput(render_value=False),
        label="New client secret (leave blank to keep the saved one)",
    )

    class Meta:
        model = GoogleAppConfig
        fields = ["client_id"]

    def save(self, commit=True):
        obj = super().save(commit=False)
        raw = self.cleaned_data.get("client_secret_input")
        if raw:
            obj.set_client_secret(raw)
        if commit:
            obj.save()
        return obj


@admin.register(GoogleAppConfig)
class GoogleAppConfigAdmin(admin.ModelAdmin):
    form = GoogleAppConfigAdminForm
    list_display = ("client_id", "updated_at")

    def has_add_permission(self, request):
        return not GoogleAppConfig.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(GmailConnection)
class GmailConnectionAdmin(admin.ModelAdmin):
    list_display = ("user", "email_address", "status", "connected_at", "last_sync_at")
    # encrypted_credentials deliberately excluded entirely: admin never renders credential material.
    fieldsets = [
        (None, {"fields": ("user", "email_address", "scopes", "status")}),
        ("Dates", {"fields": ("connected_at", "last_sync_at")}),
    ]
    readonly_fields = ("connected_at", "last_sync_at")


admin.site.register(EmailImport)
