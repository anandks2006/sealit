from django.core.management.base import BaseCommand

from notifications.services import generate_reminders


class Command(BaseCommand):
    help = "Generate idempotent warranty-expiry and evidence-review reminders, then email anything due or previously failed."

    def handle(self, *args, **options):
        created = generate_reminders()
        self.stdout.write(self.style.SUCCESS(f"Created {created} new notification(s)."))
