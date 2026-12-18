# Implementation status

Last updated: 2026-12-18 · PRD v1.0 · Phases 0–9 implemented in this repository.

## Added since 2026-12-11
- Cross-user isolation sweep (no leaks found); complete export; account deletion also removes product photos.
- OCR: OCRia-nano-1 engine (warm in-process), fast pass + retry, text-angle deskew, decimal/tax/total repairs; structured sources (GST/UPI/GS1/product QR, barcodes, email JSON-LD, HTML-only emails). See `docs/OCR_PIPELINE.md` for measured numbers (synthetic only).
- Reminders actually delivered (SMTP settings, delivery tracking + retry, due-date emails, hourly scheduler, `send_test_email`), return-window tracking, recurring maintenance.
- Resale pack, product editing with manual/support links, cost of ownership, barcode/QR/IMEI product matching, household access.
- Warranty claim tracker (timeline, status steps, follow-up reminders) and manual warranty creation in the SPA.
- Bug fixes: PDFs crashed on markup-like text; Gmail import dropped real PDF attachments (served by id).
- **Not verified:** Docker build, Gmail against a real account, OCR on real phone photos, any real-device/PWA behaviour.

## Tests (observed runs)
- `python manage.py test` → **200 tests, OK** (2026-12-18; earlier: 146) (full re-run observed after React-only migration + Claim Kit/insurance additions). Docker image built and smoke-tested (migrate + collectstatic + gunicorn, `/health` 200, login 200). OCR benchmark re-run with perspective correction: perspective variant 1.00 field accuracy, no regressions.
- **Money-moment exports:** Warranty Claim Kit (full packet PDF with claim letter, purchase/warranty/service/documents) at `GET /api/products/<id>/claim-kit.pdf`, and Insurance Inventory Snapshot (PDF + CSV, purchase-price basis) at `/api/insurance-snapshot.pdf|.csv`, both covered by API tests.
- **Frontend consolidation:** React SPA is now the only UI (served at `/`); Django templates and template views removed, missing modules ported to the JSON API + React pages (Purchases, Service, Ownership, Passport, Sharing, Gmail with guided staff setup, Notifications, Settings). Vendored `.claude/` tooling is gitignored/untracked.
- `python manage.py check` → **0 issues**.
- Migrations apply cleanly on a fresh SQLite database (`migrate` run observed).
- Live server smoke: `runserver` → login page HTTP 200, `/` redirects to login (302).
- **Real PaddleOCR run (observed):** paddleocr 3.8.0 + paddlepaddle 3.3.1 installed; `scripts/ocr_benchmark.py --engine paddle` completed all variants — field accuracy: clean 1.00, blurred 0.75, faded 1.00, low-res synthetic 0.00, rotated 0.50, shadow 1.00, noisy 1.00 (~20 s/image CPU, medium models). Synthetic corpus only; no universal accuracy claimed (§10.4).

## Requirements status

### Completed
- **AUTH-01..08** email registration/login/logout, Django password reset + change, profile (name/currency/date format/timezone/photo), account deletion with file cleanup, ZIP/JSON export, audit logging of auth events. Custom user model from day one.
- **DASH-01..05** dashboard from real per-user records: totals, category grouping, active/expiring/expired warranties, missing-information products, recent products/services/evidence, needs-review count, mobile-usable, empty states with first-product CTA. Every stat links to its filtered list.
- **PROD-01..10** manual create/edit, archive (restore supported) instead of destructive delete, search (name/brand/model/manufacturer/model-number/identifiers) + category/status filters + pagination, private photos, multiple identifiers with non-blocking duplicate warnings, products without purchase/invoice/serial, extensible seeded categories, lifecycle events.
- **PUR-01..08** purchases with multi-item formset, item→product links (owner-validated), incomplete purchases allowed, totals kept separate from item sums (subtotal/tax/discount/delivery breakdown, `computed_total`).
- **EVID-01..15** upload (PDF/image/TXT, multi-file) + pasted text (SMS/WhatsApp/email), classification, explicit state machine (RECEIVED→PROCESSING→NEEDS_REVIEW→ACCEPTED/REJECTED/DUPLICATE/FAILED with guarded transitions), private originals preserved, SHA-256 duplicate detection, retry, multi-record associations with removal that keeps evidence, provenance (source type/reference/timestamps). Gmail import path included (EVID via §4.14).
- **OCR (§4.6)** OpenCV preprocessing (grayscale/deskew/denoise/CLAHE/upscale/threshold, quality metrics + warnings), PaddleOCR-primary/Tesseract-secondary adapters with honest unavailable-engine failures, deterministic extraction (retailer, invoice/order, date, money breakdown, currency, serial, line items) with confidence hints, raw output preserved separately, user correction/confirmation timestamps, retry with options, partial extraction, manual entry on failure. Benchmark script `scripts/ocr_benchmark.py` with controlled degradations (§10).
- **WAR-01..10** manual + evidence-derived creation (user-confirmed), multiple coverages per product, **calculated** status incl. UNKNOWN≠EXPIRED and claim states, remaining-days, separate claim records, document links. No verification claims anywhere in UI.
- **SERV-01..06** service records (all §4.8 fields), claim linking rules, chronological history, edit/delete, evidence association support.
- **OWN-01..09** non-purchase acquisitions, transfers, append-only chronological history, current-owner derivation, previous owners without Sealit accounts, USER_RECORDED vs verified distinction (form cannot self-verify).
- **PASS-01..09** passport page for every product (missing ≠ recorded-verified, generation date shown), local ReportLab PDF with owner-selected sections, links into records for the owner.
- **SHARE-01..09** registered-user shares + token links (secrets.token_urlsafe, SHA-256 stored, show-once), per-section + per-document opt-in, optional password/expiry/max-views, revocation + audit events, server-side enforcement on page/image/files, no internal IDs on public pages.
- **SEARCH-01..04** per-user product/purchase/evidence/warranty search & combinable filters, pagination, missing-field safe.
- **NOTIF-01..05** in-app notifications, email opt-out + days-ahead preference, idempotent generation (`generate_reminders`, dedup keys), delivery failure isolation.
- **Gmail (§4.14)** OAuth connect/callback/disconnect+revoke, read-only scope, encrypted credential storage, message search/list, selected import with attachment allow-list, DB-unique dedupe, graceful unconfigured state; core fully functional without it.
- **§13.4 end-to-end** covered by `dashboard.tests.EndToEndWorkflowTests` (register→receipt→review/accept→purchase+2 products→warranty→service→passport→PDF→share→access→revoke→denied).

### Partially implemented / operator-dependent
- **Live Gmail OAuth** requires the operator's Google Cloud client + consent verification (§4.14 deployment note); code paths are complete and the import service is tested with mocked/normalised messages, but a live Google round-trip was not executed in this environment (no credentials available). UI explains setup when unconfigured. **Completed 2026-12-11:** app OAuth client credentials are now managed properly — staff save Client ID/Secret in the UI/admin, stored Fernet-encrypted in the DB (`GoogleAppConfig`), no plaintext `.env` needed (env vars kept as fallback); per-user OAuth connect with `state` verification + automatic token refresh; exact redirect URI shown in-UI. Awaiting only the operator creating the Google app client, pasting it into the staff form, and completing browser consent.
- **PaddleOCR**: verified working locally (see Tests above) with the v3 adapter, incl. two compatibility fixes found by actually running it: v3 `predict()` result parsing (list of OCRResult dicts) and disabling paddlex MKLDNN-by-default via env at import (oneDNN/PIR crash on this Windows CPU). On machines without `requirements-ocr.txt`, image OCR records FAILED with instructions while text/PDF extraction and manual review keep working. See DECISIONS D4.
- **Background OCR queue**: `process_evidence_queue` management command drains the RECEIVED queue (`--once` batch or `--watch` loop); the synchronous Run/Retry button remains for immediate processing. Pipeline is a single replaceable service either way.

### Completed in the 2026-12-11 completeness pass
- **Cross-account ownership transfer acceptance** (formerly deferred per §4.9): sender creates a pending transfer to a registered user; product changes owner only on recipient acceptance (reject/cancel leave ownership untouched); full history travels; audited + notified.
- **Background OCR worker**: `manage.py process_evidence_queue` (`--once` for cron/Task Scheduler, `--watch` poll loop) drains RECEIVED items through the same pipeline service.
- **Malware scanning hook** (§7.3): `SEALIT_MALWARE_SCANNER_CMD` (exit 0/1 convention, e.g. clamscan) applied to manual + Gmail attachments; per-file `scan_status` recorded (SKIPPED when unconfigured — never faked).
- **PostgreSQL config** (§6.6): `DATABASE_URL` support in settings + `requirements-postgres.txt`; parser unit-tested.
- **Benchmark dataset mode** (§10): `ocr_benchmark.py --dataset-dir` evaluates SROIE/CORD-style image+ground-truth pairs (CER + field accuracy, reproducibility header); verified with real PaddleOCR (CER 0.000, fields 4/4 on a 2-image labelled set).
- **User-created reminders** (§4.13) with due dates; **evidence search over OCR text**; **CSRF enforcement test**; **profile-photo serving** endpoint.

### Remaining non-code items (operator actions, not implementation gaps)
- Paste real Google OAuth credentials into `.env` and complete browser consent for a live Gmail round-trip (documented in GMAIL_INTEGRATION.md).
- Production deployment settings (secret keys, secure cookies, PostgreSQL provisioning if desired) per SECURITY.md.
- Benchmarking against the actual SROIE/CORD corpora (data + licences supplied by the evaluator; the harness is implemented and verified).

### Hardening pass (2026-12-11, after external code review)
Defects found by review and fixed, each with a regression test (`python manage.py test` → 133 tests):
- **File upload form was broken** — Django 5.2 multi-file widget returned a list a plain `FileField` cannot clean, so every file upload failed validation (only pasted-text flows were tested). Now a proper `MultipleFileField`.
- **Docker/SQLite path** — `sqlite:////abs/path` was parsed as a relative path.
- **Warranty status** stored column went stale after the end date; replaced by `cancelled` flag + always-derived status (migration `warranties/0002`, data-preserving). Claims prefetched (no N+1).
- **Share links**: view counter was read-modify-write (could exceed `max_views`) → atomic conditional UPDATE; password guessing rate-limited (5 / 15 min per link+IP, per-process cache); files re-verified at serve time; `never_cache`.
- **Ownership transfer** hides the seller's financials from the buyer (purchase links, service costs, invoice/receipt evidence detached; warranties, identifiers, service history, ownership timeline travel; the seller's own purchase records are untouched) and now revokes the previous owner's share links/shares; acceptance claimed atomically.
- **Evidence state transitions** are compare-and-swap (two workers could both claim one item); text-duplicate detection uses an indexed `text_hash` (migration `evidence/0004`, backfilled).
- **Dashboard** "missing information" count covered only the first 50 products; now SQL-filtered.
- **Settings fail closed**: DEBUG off by default, no insecure default secret key, `ALLOWED_HOSTS` defaults to localhost, secure cookies on when not DEBUG, proxy/HSTS/CSRF-origin env support.
- **Async OCR** (`SEALIT_OCR_ASYNC`) with a worker service; compose stack is now Postgres + web + worker + scheduler; Tesseract installed in the image.
- Not verified in this pass: the Docker images were **not built** (no Docker daemon in the review environment); the compose file is unexecuted. Rate limiting uses a per-process cache (effective limit scales with gunicorn workers).

### Product pass (2026-12-11): making it worth using
- **One-confirm capture**: receipt → review screen pre-filled with purchase, a product named from the first line item, and the warranty length read from the text ("2 year warranty", "Warranty: 12 months"); one confirm creates purchase + product + warranty (end date calendar-computed) and links the receipt to all three.
- **Today dashboard**: scan/upload call-to-action and a "Needs your attention" list (warranties ending soon, receipts to review, transfers offered to you, products with no warranty) ahead of the statistics.
- **Claim kit** (`/products/<id>/claim-kit/`): coverage, reference, claim contact, serial, purchase date, service history, downloadable documents and a copy-ready support message.
- **Transfers carry documents**: non-financial documents are copied to the buyer as files they own (seller's originals untouched); financial evidence/costs/purchase links stay with the seller.
- UI redesign done for shell, dashboard, products, warranties, evidence list, auth, passport, claim kit (static/css/app.css, partials/icons.html). Not restyled: evidence detail/create/camera, purchases, service, ownership, sharing manage, settings, Gmail, password reset, forms (global CSS only). Warranty length extraction is regex-only and untested on real receipts.

### Known defects
None known from the test suite. Defects found during development (multiple-upload widget, migration-serializable upload callables, seed-migration slugs, deskew dtype, extension spoofing detection) were fixed and are regression-tested.

### Outstanding risks
- PaddleOCR install size / first-run model download on the deployment machine (mitigated by adapter degradation, D4).
- Gmail production use needs Google verification review timelines (operator task, GMAIL_INTEGRATION.md).

## UI v2 (PWA-ready)
- Dashboard hero with coverage ring, coverage runway timeline (warranties), avatar thumbs, whole-card tap targets, entrance motion + cross-document view transitions (reduced-motion safe), Ctrl/Cmd+K and `/` command palette (native `<dialog>`), toasts, submit double-click guard.
- PWA: `viewport-fit=cover`, safe-area insets (topbar, floating tab bar, sheets, toasts), standalone-mode rules, glass tab bar, no CDN assets.
- Verified (Playwright, Chromium only): 39 routes x 15 contexts (320/360/390/430 phones, 844x390 landscape, 768, 1024, 1280, 1440, 1920, 2560, 150% text, dark, 200% zoom) show no horizontal scroll or off-screen elements and no JS errors; axe-core clean (light/dark, reduced motion) on 8 key pages; palette/toast behaviour checked on desktop and phone viewports.
- Not verified: Safari/iOS and Firefox rendering, a real installed PWA on a device, screen readers, the 2560px layout beyond overflow checks.
