# Decisions log

## D1 — Greenfield build (Phase 0 audit)
No Sealit code existed anywhere in the workspace; unrelated coursework projects were left untouched. New repo at `Sealit/`, Python 3.13 venv, Django 5.2 LTS.
*Why:* PRD §18.1–18.6 requires audit-before-code; there was nothing to preserve or migrate.

## D2 — Server-rendered Django templates; no DRF, no JS framework (superseded: the React SPA is now the only UI, over a small JSON API)
PRD §6.4 allows DRF only if an API layer is genuinely needed. Watermelon catalog entries were evaluated (React/shadcn + lucide-react/recharts) and rejected for this stack; their sidebar/stats layout patterns informed the templates. Custom CSS, zero CDN → fully offline-capable (§11.5).

## D3 — Explicit evidence-association models
FKs to Product/Purchase/Warranty/ServiceRecord instead of generic content-types (§5.10 permits either). Chosen for DB-level integrity and simpler same-owner validation.

## D4 — OCR adapters with honest degradation
(Superseded 2026-12-18: OCRia-nano is the bundled default, see below.) PaddleOCR primary per §4.6/§10, Tesseract secondary. Both lazy-imported; unavailable engines produce recorded FAILED extractions, originals preserved, manual entry always available. Deterministic extraction rules are engine-independent and unit-tested. Paddle install is isolated in `requirements-ocr.txt` (large download; first run fetches models).

## D5 — Synchronous OCR from an explicit action (initial deployment)
Uploads land in RECEIVED; "Run OCR" executes the pipeline service synchronously. This matches "initial development" scope (§11.1 allows a self-hosted worker later); the service boundary (`process_evidence_item`) is where a queue plugs in without view changes. Pasted text processes immediately (no engine call).

## D6 — Warranty status is calculated, never free-text
Stored status is recomputed from dates + latest claim on every save; only CANCELLED is manually settable. Prevents contradictory states (PRD §4.7).

## D7 — Share-link tokens: raw shown once, SHA-256 stored
Per SHARE-02. Revocation/expiry/view-limit/password checks run on every protected request (page, image, files).

## D8 — Gmail config-gated with mocked-service tests
Live Google OAuth needs operator Cloud project + verification (§4.14 deployment note). The import service is fully implemented and tested with normalised fake messages; UI degrades to an explanatory state when unconfigured, and core workflows never depend on it.

## D9 — Private media outside URL space
`PRIVATE_MEDIA_ROOT` + owner-checked serving views. UUID storage names are a second layer, never the access control.

## D10 — Products archive, never hard-delete
PROD-10: archival preserves audit/ownership history; restore is supported. Evidence deletion exists but is explicit + confirmed.

## 2026-12-18
- **OCR engine:** OCRia-nano-1 (CPU, ~110 MB) over a larger model; reduce OCR need with structured sources (QR/barcode, email JSON-LD, PDF text) instead.
- **Reminders:** email + in-app only, with delivery tracking and retry; push deferred with the PWA work.
- **Household:** act-as switch with an allowlist rather than rewriting ~50 owner-scoped queries; trade-off is that new API areas must be allowed explicitly.
- **Resale pack:** shares no price, invoice or serial numbers by default (matches the transfer privacy rule: financial details hidden, product facts travel).
