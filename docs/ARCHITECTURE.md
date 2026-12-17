# Architecture

Sealit is a **Django modular monolith** (PRD §6.1/6.2): one deployable process, one database, apps separated by responsibility. No microservices, no DRF — a session-auth JSON API (`api` app) serving the React SPA (`web/` → built into `static/app/`, served at `/`); Django templates were removed, per PRD §6.4–6.5), no CDN assets — the app runs fully offline-capable (§11.5) after dependencies and the frontend build.

## Apps

| App | Responsibility |
|---|---|
| `config` | Settings (env-driven), root URLs, WSGI/ASGI |
| `coreutils` | Private media storage helpers shared by file-owning models |
| `accounts` | Custom email-login user model, auth flows, profile, export, account deletion |
| `api` | JSON API for the React SPA (session auth, owner-scoped); includes today/dashboard summaries |
| `catalog` | Product categories (seeded by data migration) |
| `products` | One record per physical item; identifiers and generic lifecycle events |
| `purchases` | Transactions and purchase items (kept distinct from products) |
| `evidence` | Inbox intake, private attachments (SHA-256 + malware-scan hook), state machine, extractions, explicit associations; `process_evidence_queue` worker command drains RECEIVED items |
| `ocr_engine` | OpenCV preprocessing, PaddleOCR/Tesseract adapters, deterministic extraction rules, pipeline |
| `warranties` | Coverage records with **calculated** status; claims as separate records |
| `servicing` | Repair/maintenance history |
| `ownership` | Append-only ownership events; current-owner derivation; cross-account transfers pending recipient acceptance (product owner changes only on accept) |
| `passports` | Consolidated passport presentation + local ReportLab PDF |
| `sharing` | Registered-user shares and hashed-token public share links |
| `integrations` | Gmail OAuth (config-gated), encrypted credentials, idempotent message import |
| `notifications` | In-app notifications + idempotent reminder generation (management command) |
| `audit` | Append-only audit events (never stores secrets/document contents) |

## Key design choices

- **Product ≠ purchase.** `Purchase` has many `PurchaseItem`s; each item may link to one `Product`. Products exist without purchases/invoices/serials.
- **Evidence never auto-confirms.** OCR output lives in `EvidenceExtraction`; only the review form's accepted values create/alter confirmed records (`evidence.services.accept_review`).
- **Explicit evidence associations** (FKs to Product/Purchase/Warranty/ServiceRecord) instead of generic content-types — database-level integrity, same-owner enforced in `clean()`.
- **Calculated warranty status.** Stored status is synchronised on save from dates + latest claim state; only `CANCELLED` is manually settable.
- **Private files.** `PRIVATE_MEDIA_ROOT` sits outside any URL space; every download goes through an ownership-checked view.
- **Share links store only SHA-256(token).** The raw token is shown once at creation.
- **Gmail credentials** are Fernet-encrypted at rest (`integrations.crypto`), server-side only, never rendered (admin fieldsets exclude the field entirely).
- **Background work.** OCR runs synchronously from the explicit "Run OCR" action, or asynchronously via the self-hosted `process_evidence_queue` management command (batch `--once` for cron/Task Scheduler, or `--watch` poll loop). Both paths call the same service function (`ocr_engine.pipeline.process_evidence_item`); queue items are claimed by the RECEIVED→PROCESSING transition (PRD §11.1).

## Request flow (evidence)

upload/paste/Gmail → `EvidenceItem(RECEIVED)` (+ duplicate detection) → pipeline: preprocess variant → OCR text → deterministic extraction → `EvidenceExtraction` + `NEEDS_REVIEW` (or `FAILED` with reason) → user edits/confirms in review form → optional purchase/product creation + associations → `ACCEPTED`.
