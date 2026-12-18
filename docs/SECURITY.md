# Security

Concise security notes for Sealit operators (PRD §7). The implementation enforces these server-side; hiding UI elements is never treated as authorisation.

## Authentication & sessions
- Django's password hashers/validators; email is the login identifier (custom user model from day one).
- CSRF protection on all state-changing requests (Django middleware + tokens in every form).
- `SESSION_COOKIE_HTTPONLY` always; set `DJANGO_SESSION_SECURE=1`, `DJANGO_CSRF_SECURE=1`, `DJANGO_SSL_REDIRECT=1` behind HTTPS in production. Session age configurable (`DJANGO_SESSION_AGE`).

## Data isolation
- Every queryset in every view is scoped by `request.user` (directly or via `product__owner` chains). Object fetches use `get_object_or_404(..., owner=request.user)` patterns — cross-user access yields 404.
- Associations (evidence↔records, purchase items↔products, service↔claims) validate same-owner in model `clean()` and are re-validated through owner-filtered querysets in views. Client-submitted owner ids are never trusted.

## Files
- Private storage root (`PRIVATE_MEDIA_ROOT`, default `./private_media`) is outside static/media URL space; downloads go through ownership-checked views (`evidence_download`, `products:photo`, share-gated endpoints).
- Uploads validated by extension allow-list **and** magic-byte content sniffing (PDF/JPEG/PNG/WebP/TXT), size-capped (`SEALIT_MAX_UPLOAD_BYTES`, default 10 MB), stored under generated UUID names (no path traversal, no original-name collisions).
- Originals are never overwritten by OCR; preprocessing works on in-memory variants.
- Optional malware scanning: set `SEALIT_MALWARE_SCANNER_CMD` (exit 0 = clean, 1 = infected, e.g. `clamscan --no-summary`). Infected uploads/imports are rejected/skipped; every attachment records `scan_status` (SKIPPED/CLEAN/INFECTED/UNAVAILABLE) — SKIPPED is shown as such, never dressed up as CLEAN.
- Database via `DATABASE_URL` (PostgreSQL in production recommended; see `requirements-postgres.txt`); SQLite remains the zero-config development default.

## Sharing
- Tokens: `secrets.token_urlsafe(32)`; only SHA-256 hashes stored. Revocation/expiry/max-views checked on **every** request (page, image, each file). Documents require the `documents` section **and** the specific attachment id in `document_ids`.
- Optional link passwords are hashed with Django's `make_password`. Password-gated links also require the per-session verification flag for file/image endpoints.
- Public pages expose no internal database IDs and no owner account details beyond recorded owner descriptions inside permitted sections.

## Gmail OAuth
- Read-only scope (`gmail.readonly`); passwords never requested. Per-user tokens encrypted with Fernet (`SEALIT_TOKEN_KEY` in production — a 32-byte urlsafe-base64 key; the SECRET_KEY-derived fallback is development-only). Tokens never logged, never rendered (admin fieldsets exclude the credential field), disconnect revokes best-effort and deletes stored material.
- The Sealit *app* OAuth client secret follows the same rule: stored Fernet-encrypted in the database (`GoogleAppConfig`, staff-only write-only form in UI/admin), never in plaintext files; env vars are an optional fallback. OAuth `state` is verified on callback; each save/connect/disconnect is audit-logged.

## Provenance honesty
UI distinguishes missing / user-recorded / OCR-extracted / confirmed values. Sealit never claims independent verification of ownership or warranty validity (ownership events default to `USER_RECORDED`; the form cannot self-upgrade to `VERIFIED`).

## Tests
Cross-user access (products, purchases, evidence files, warranties, services, passports, shares), revoked/expired/view-limited links, spoofed uploads, and cross-user associations are covered by automated tests — see TESTING.md.

## Household access
`accounts.household.ActingAsMiddleware` lets an accepted member act as the owner for `/api/` requests (`session["acting_as"]`), so every existing owner-scoped query applies unchanged. It is an allowlist: only today/products/purchases/warranties/service/evidence/maintenance/household/session/logout are reachable and `resale-pack` is denied; profile, export, Gmail, sharing, notifications, ownership and account deletion return 403. Membership is re-checked on every request (removal is immediate). Audit events written while acting carry `acted_by` (the member's email). Invites answer identically whether or not the email has an account. Any new API area is blocked for members until added to `ALLOWED`.

## Other notes
Product text is escaped before it reaches ReportLab PDFs (claim kit, passport, snapshot). Saved manual/support links must be http(s). GST e-invoice QR signatures are not verified; QR/OCR values are candidates for review.
