from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Send a test email to check that reminder delivery (SMTP settings) works."

    def add_arguments(self, parser):
        parser.add_argument("to")

    def handle(self, *args, to, **options):
        if "console" in settings.EMAIL_BACKEND:
            self.stdout.write(self.style.WARNING("EMAIL_HOST is not set: the message is only printed, not delivered."))
        try:
            send_mail("[Sealit] Test email", "Reminder emails from Sealit are working.", None, [to], fail_silently=False)
        except Exception as exc:
            raise CommandError(f"Sending failed: {exc}")
        self.stdout.write(self.style.SUCCESS(f"Sent to {to} via {settings.EMAIL_BACKEND}."))
