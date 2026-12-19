"""Scheduled Gmail autopilot sweep (PRD-adjacent zero-effort capture).

    python manage.py gmail_auto_import              # all enabled connections
    python manage.py gmail_auto_import --user ada@example.com

Schedule with cron / Windows Task Scheduler, e.g. hourly. New matching mail
lands in the Evidence Inbox as RECEIVED (deduped) — confirmation is always
a human step in the review screen.
"""
from django.core.management.base import BaseCommand

from integrations.gmail_service import run_auto_import
from integrations.models import GmailConnection


class Command(BaseCommand):
    help = "Import new Gmail messages matching each user's saved autopilot search into the Evidence Inbox."

    def add_arguments(self, parser):
        parser.add_argument("--user", default="", help="Only run for this account email.")

    def handle(self, *args, **options):
        connections = GmailConnection.objects.filter(
            auto_import_enabled=True, status=GmailConnection.Status.CONNECTED
        ).select_related("user")
        if options["user"]:
            connections = connections.filter(user__email__iexact=options["user"])
        total_imported = total_skipped = 0
        for connection in connections:
            result = run_auto_import(connection)
            total_imported += result["imported"]
            total_skipped += result["skipped"]
            detail = result.get("reason") or f"imported {result['imported']}, skipped {result['skipped']}"
            self.stdout.write(f"{connection.user.email}: {detail}")
        self.stdout.write(self.style.SUCCESS(
            f"Gmail autopilot done: {total_imported} new imported, {total_skipped} already known."))
