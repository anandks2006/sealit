# Routes & API

Sealit has **one frontend: the React SPA** (`web/`, built to `static/app/`, served by Django at `/` for every client-side route). There are no server-rendered pages (Django admin excepted). All data flows through the session-authenticated JSON API under `/api/` (CSRF enforced; every query scoped to `request.user`).

## Serving
| Route | Purpose |
|---|---|
| `/` and any unmatched path | React SPA `index.html` (`api.views.spa`); unknown `api/`/`admin/` paths 404 |
| `/health/` | Liveness/readiness JSON (unauthenticated) |
| `/sw.js` | PWA service worker (root scope) |
| `/static/...` | Built SPA assets, icons, manifest (WhiteNoise in production) |
| `/admin/` | Django admin (operators; Gmail credential fields excluded) |

## OAuth redirect endpoints (no HTML)
| Route | Purpose |
|---|---|
| `/accounts/google/login/` + `/accounts/google/callback/` | Sign in with Google (OIDC account chooser → verified claims → session) |
| `/accounts/settings/avatar/` | Own profile photo (private file) |
| `/integrations/gmail/connect/` + `callback/` | Per-user Gmail read-only consent flow |

## JSON API (`/api/`, session auth unless noted)
Auth: `session/` (GET, CSRF cookie), `login/`, `logout/`, `register/`, `password-reset/`, `password-reset/confirm/` (all POST).
Data: `today/` · `products/` (GET/POST, `?q=` incl. serial search) · `products/<id>/` · `products/<id>/photo/` · `products/<id>/identifiers/` (POST) · `products/<id>/archive|restore/` (POST) · `purchases/` + `purchases/<id>/` · `warranties/` · `service/` · `ownership/` (+ `ownership/transfers/<id>/accept|reject|cancel/`) · `products/<id>/passport/` + `passport.pdf?sections=…` · `evidence/` (GET/POST multipart, `?status=&q=`) · `evidence/<id>/` · `evidence/<id>/files/<aid>/` · `evidence/<id>/process/` · `evidence/<id>/review/`.
Sharing: `sharing/` (manage data) · `sharing/links/` (POST, returns one-time URL) · `sharing/links/<id>/revoke/` · `sharing/shares/` (POST) · `sharing/shares/<id>/revoke/` · `sharing/received/<id>/` · public (token-as-capability, unauthenticated): `public/passports/<token>/`, `.../unlock/`, `.../files/<aid>/`, `.../image/`.
Features: `products/<id>/` (GET; POST/PATCH edits name/brand/model/manual_url/support_url, http(s) links only; includes `cost`) · `products/<id>/maintenance/` (GET/POST) · `maintenance/<id>/done|delete/` · `products/<id>/resale-pack/` (POST: 30-day link without financials + listing text) · `products/<id>/claim-kit.pdf` · `insurance-snapshot.pdf|.csv` · purchases accept `return_days`/`return_by` and `today/` lists closing return windows and due maintenance.
Claims: `warranties/` (GET; POST creates a warranty) · `claims/` (GET; POST starts a claim on one of your warranties, follow-up in 7 days) · `claims/<id>/` (timeline) · `claims/<id>/update/` (status/note/resolution/follow_up_on). Open claims past `follow_up_on` generate a reminder (in-app + email); an update pushes the next chase 7 days out, closing a claim clears it.

Search/report/calendar: `search/?q=` (products, purchases, warranties, service; min 2 chars) · `reports/?year=` (spend and repair cost per currency, top retailers, claims; never converts currencies) · `calendar/` (GET returns your secret feed URL; `calendar/regenerate/` POST replaces it) · `/calendar/<token>.ics` (unauthenticated by design: the token is the credential; warranty ends, return deadlines, maintenance, claim follow-ups; 3-day alarm; not reachable by household members).
Household: `household/` (members, invites, registries shared with me) · `household/invite|accept/<id>|remove/<id>|switch/` (POST). While switched (`session["acting_as"]`), only `today, products, purchases, warranties, service, evidence, maintenance, household, session, logout` are reachable (others return 403); `session/` reports `acting_as`.
Gmail: `gmail/status/` · `gmail/app-config/` (staff POST) · `gmail/disconnect/` · `gmail/messages/?q=` · `gmail/import/` (returns imported/skipped/failed).
Account: `notifications/` (+`/<id>/read/`, `/read-all/`) · `profile/` (GET/POST incl. photo) · `password-change/` · `set-password/` · `export/` (ZIP download) · `delete-account/`.

Rebuilding the frontend after editing `web/src`: `cd web && npm install && npm run build` (output lands in `static/app/`).
