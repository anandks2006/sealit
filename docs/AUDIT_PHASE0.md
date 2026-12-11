# Phase 0 — Repository Audit and Implementation Plan

Date: 2026-12-11 · PRD version: 1.0 (approved product direction)

## 1. Audit findings

| Check | Result |
|---|---|
| Existing Sealit repository | **None found** — no `Sealit` folder, no Sealit code anywhere under the Desktop workspace. The other Django projects present (exam exercises under `exam/`) are unrelated coursework and must not be overwritten. |
| Working tree / git | Workspace root is not a git repository. A new repository was initialised at `Desktop\Sealit`. |
| Existing models/views/tests | None for this product. **Greenfield build.** |
| Python | 3.13.15 |
| Django | Not installed globally → created project venv `Sealit\.venv`, installed Django 5.2.20 (LTS), ReportLab, Pillow, cryptography, pytesseract, opencv-python-headless 5.1.0 — all verified importable. |
| Tesseract binary | **Not present** on this machine (pytesseract wrapper exists). Engine adapter must degrade gracefully. |
| PaddleOCR / PaddlePaddle | Not installed globally. `paddlepaddle 3.3.1` is published for this Python; installing the full Paddle stack is a heavyweight, optional step (see `requirements-ocr.txt`). The OCR engine is built adapter-style so the core app runs and is fully testable with or without Paddle installed. |
| Google Gmail client libs | Not installed. Gmail integration is built behind lazy imports + env config; the core application must (per PRD §4.14/§14.20) work fully without it. |
| Internet access | pip works (used for venv install). |

Conclusion: Phase 0 starts from an empty folder. There is no migration risk and no existing work to preserve. The first deliverable (this audit + plan) is produced before any application code, per PRD §18.6.

## 2. Implementation plan (phases per PRD §12)

1. **Phase 1 — Foundation**: Django project, custom user model, auth (register/login/logout/reset/change password), base UI + navigation, profile settings, audit logging, initial tests.
2. **Phase 2 — Product Registry & Purchases**: categories, products + identifiers + events, purchases + items, search/filter, product detail.
3. **Phase 3 — Evidence Inbox**: uploads (files + pasted text), private storage, state machine, duplicate detection (SHA-256 checksum + Gmail message id), review UI, associations.
4. **Phase 4 — OCR**: OpenCV preprocessing (independent, tested functions), PaddleOCR primary adapter / Tesseract secondary / honest unavailable-engine failure, deterministic rule-based field extraction, quality indicators, retry, extraction preserved separately from confirmed records. Benchmark script + corpus notes in `docs/OCR_PIPELINE.md` (no invented accuracy target, per §10.4).
5. **Phase 5 — Warranty & Service**: coverage records with **calculated** status, claims, service records, evidence attachment.
6. **Phase 6 — Ownership**: ownership events, timeline, current-owner derivation, transfer preserves history.
7. **Phase 7 — Passport & Sharing**: consolidated passport, local PDF (ReportLab) with section selection, registered-user sharing, hashed-token share links with password/expiry/max-views/revoke.
8. **Phase 8 — Gmail**: OAuth 2.0 connect/disconnect (env-configured Google client; graceful "not configured" state), message import service into Evidence Inbox with `unique_together(connection, gmail_message_id)` dedupe. Mocked-service tests; live Google verification is an operator task documented in `docs/GMAIL_INTEGRATION.md`.
9. **Phase 9 — Dashboard, notifications, hardening**: dashboard widgets from real records, idempotent reminder generation (management command + in-app + optional email), JSON/ZIP export, account deletion, security tests, docs.

## 3. Architecture decisions (recorded in DECISIONS.md)

- Modular monolith, one Django app per responsibility (§6.2), **explicit link models** for evidence associations (FKs to Product/Purchase/Warranty/ServiceRecord) instead of generic content-types, for DB-level integrity (§5.10 permits this).
- Private files live in `PRIVATE_MEDIA_ROOT` (outside static/media URLs) and are served only through ownership-checked views (AUTHZ §3.2/§7.3).
- No DRF: server-rendered Django templates per §6.4–6.5. Watermelon catalog entries are React/shadcn and cannot be installed into this stack; their layout patterns informed the sidebar/dashboard design only.
- Frontend: hand-written responsive CSS (no CDN), so the app works fully offline (§11.5). Serif display headings + system sans body; deep teal "seal" palette — deliberately not a generic SaaS kit.

## 4. Risks

| Risk | Mitigation |
|---|---|
| PaddlePaddle install size / Python 3.13 wheel availability on the deploy machine | OCR adapters lazy-import; deterministic extraction + preprocessing are independently tested; engine-unavailable produces a recorded FAILED extraction with manual entry intact (never fabricated data, §4.6.7). |
| Gmail OAuth requires operator Google Cloud setup | Config-gated; UI explains state; core fully usable disconnected (§4.14). |
| Scope size (21 data entities, 9 phases) | Incremental phases, tests per phase, honest `IMPLEMENTATION_STATUS.md`. |

## 5. Verification approach

`python manage.py test` (Django test suite) executed after each phase and at the end; results recorded verbatim in `IMPLEMENTATION_STATUS.md`. No test result is claimed unless observed (§18.4).
