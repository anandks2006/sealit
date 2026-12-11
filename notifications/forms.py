from django import forms

from .models import Notification


class ReminderForm(forms.Form):
    title = forms.CharField(max_length=200)
    message = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}))
    due_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        help_text="When should this reminder surface?",
    )
    notification_type = forms.ChoiceField(
        choices=[
            (Notification.Type.CUSTOM, "Reminder"),
            (Notification.Type.MAINTENANCE, "Maintenance reminder"),
        ],
        initial=Notification.Type.CUSTOM,
    )
