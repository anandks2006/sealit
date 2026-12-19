# Testing

Run the full suite (Django test runner, in-memory test DB):

```
python manage.py test
```

## Coverage by area (233 tests at last full run)
- **accounts**: registration/login/logout/profile, duplicate email, delete-account confirmation, ZIP export contents.
- **catalog**: idempotent category seeding, slug generation.
- **products**: manual creation without invoice/serial, identical models as separate records, multiple identifiers + duplicate warnings, archive-preserves-history, cross-user 404s (detail/edit/photo), serial search.
- **purchases**: multi-item purchases linked to products, computed line totals, other-user product link rejected, tax/discount/delivery total separation, formset create view, cross-user 404.
- **evidence**: upload validation incl. extension spoofing, checksum duplicates (per-user), state-machine guard (no RECEIVED→ACCEPTED), cross-user association rejection, association removal keeps evidence, review-accept creates purchase+product, reject keeps original, cross-user detail/download 404.
- **ocr_engine**: labelled-field extraction (invoice/date/total/tax/serial/line items), missing-stays-missing, date/money parsing, preprocessing on synthetic documents (binary output, metadata), low-quality warnings, engine-unavailable behaviour, text pipeline → NEEDS_REVIEW, corrupt image → FAILED with original preserved.
- **warranties**: status matrix (active/expiring/expired/unknown/not-started/cancelled/claim-in-progress), date validation, multiple coverages, claim/product mismatch, cross-user 404.
- **servicing**: chronological history, claim linking rules, create view, cross-user 404.
- **ownership**: gift/inheritance, transfer preserves history, current-owner derivation, disposal status, USER_RECORDED default, cross-account Sealit transfer lifecycle (pending → accept moves product+history, reject/cancel keep ownership, non-recipient cannot respond, ex-owner loses access).
- **evidence (extra)**: malware-scanner hook (clean accepted+recorded, infected rejected, unconfigured recorded SKIPPED), background queue worker drains RECEIVED once and is idempotent, evidence search matches extracted OCR text.
- **config**: DATABASE_URL parsing for PostgreSQL/SQLite, unknown scheme rejected.
- **accounts (extra)**: CSRF-less POST rejected (403), profile-photo avatar served to owner only.
- **passports**: page content + honest missingness, PDF section selection (text-layer asserted via pypdf), cross-user 404.
- **sharing**: raw token never stored (hash only), permitted-sections-only rendering, revoked/expired/max-views denial, password flow, documents require explicit opt-in, registered-recipient view + revoke, stranger denial.
- **integrations**: credential encryption round-trip, Gmail import creates evidence + respects attachment allow-list, duplicate message no-op, unconfigured status page while core still works.
- **notifications**: idempotent reminder generation (run twice → same count), expired vs unknown, email opt-out, per-user isolation.
- **dashboard**: per-user isolation + the PRD §13.4 end-to-end lifecycle (register → receipt → review/accept → purchase with 2 items → warranty → service → passport → PDF → share → revoke → denied).

- **Improvements pass**: `/health` + root service worker + PWA manifest tests; Google-created accounts setting a password; login throttling lockout; camera capture page renders; stale-PROCESSING reclaim in the queue worker; perspective warp applied to angled documents (and skipped on blank images); QR-embedded PDF generation.
- **Deployment**: Docker image built locally; container smoke-tested (migrate on boot, WhiteNoise static, gunicorn, `/health` + login 200).

Recorded results live in IMPLEMENTATION_STATUS.md; no result is claimed without an observed run.
- **Added 2026-12:** cross-user isolation sweep over every API route (`api/test_isolation.py`), export completeness, structured sources (JSON-LD, GST QR round trip, GS1/UPI/IMEI), text-angle deskew, OCRia engine selection, SMTP delivery tracking/retry, return windows, maintenance, resale pack, cost of ownership, product edit, barcode product matching, hostile-text PDFs (`passports/test_claim_kit.py`), Gmail attachments via a fake API, household access (`accounts/test_household.py`).
