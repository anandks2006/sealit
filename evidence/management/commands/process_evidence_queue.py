"""Self-hosted background OCR worker (PRD 11.1).

Usage:
    python manage.py process_evidence_queue              # drain queue once
    python manage.py process_evidence_queue --once --limit 50
    python manage.py process_evidence_queue --watch --interval 15   # poll loop

Schedule `--once` with cron / Windows Task Scheduler, or run `--watch` as a
long-lived process next to the web server. Items are claimed by the
RECEIVED -> PROCESSING transition inside the pipeline, so concurrent
workers cannot double-process an item.
"""
import time

from django.core.management.base import BaseCommand

from evidence.models import EvidenceItem, ProcessingStatus


class Command(BaseCommand):
    help = "Process queued evidence (RECEIVED items) through the local OCR pipeline."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Process one batch and exit (default).")
        parser.add_argument("--watch", action="store_true", help="Poll forever.")
        parser.add_argument("--interval", type=int, default=15, help="Watch poll interval seconds (default 15).")
        parser.add_argument("--limit", type=int, default=20, help="Max items per batch (default 20).")
        parser.add_argument("--engine", default="", help="OCR engine override: paddle | tesseract.")

    def _reclaim_stale(self):
        """Return items stuck in PROCESSING (worker died mid-job) to the queue."""
        from datetime import timedelta

        from django.conf import settings
        from django.utils import timezone

        minutes = getattr(settings, "SEALIT_STALE_PROCESSING_MINUTES", 15)
        cutoff = timezone.now() - timedelta(minutes=minutes)
        stale = EvidenceItem.objects.filter(
            processing_status=ProcessingStatus.PROCESSING, updated_at__lt=cutoff
        )
        reclaimed = 0
        for item in stale:
            item.transition(ProcessingStatus.RECEIVED)
            reclaimed += 1
        return reclaimed

    def _drain_once(self, limit, engine):
        from ocr_engine.pipeline import process_evidence_item

        reclaimed = self._reclaim_stale()
        if reclaimed:
            self.stdout.write(f"Reclaimed {reclaimed} stale processing item(s) back to the queue.")
        queued = list(
            EvidenceItem.objects.filter(processing_status=ProcessingStatus.RECEIVED)
            .order_by("created_at")[:limit]
        )
        processed = 0
        review = 0
        failed = 0
        for item in queued:
            try:
                process_evidence_item(item, engine_name=engine or None)
            except Exception as exc:  # pipeline records failures itself; this is a safety net
                self.stderr.write(f"Evidence #{item.pk}: worker error {type(exc).__name__}: {exc}")
                failed += 1
                continue
            processed += 1
            item.refresh_from_db(fields=["processing_status"])
            if item.processing_status == ProcessingStatus.NEEDS_REVIEW:
                review += 1
            elif item.processing_status == ProcessingStatus.FAILED:
                failed += 1
        return processed, review, failed

    def handle(self, *args, **options):
        limit = options["limit"]
        engine = options["engine"]
        if not options["watch"]:
            processed, review, failed = self._drain_once(limit, engine)
            self.stdout.write(
                self.style.SUCCESS(
                    f"Processed {processed} item(s): {review} needs review, {failed} failed."
                )
            )
            return
        self.stdout.write("Watching evidence queue (Ctrl+C to stop)…")
        try:
            while True:
                processed, review, failed = self._drain_once(limit, engine)
                if processed:
                    self.stdout.write(
                        f"Processed {processed} item(s): {review} needs review, {failed} failed."
                    )
                time.sleep(options["interval"])
        except KeyboardInterrupt:
            self.stdout.write("Worker stopped.")
