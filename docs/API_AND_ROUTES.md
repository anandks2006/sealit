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
Gmail: `gmail/status/` · `gmail/app-config/` (staff POST) · `gmail/disconnect/` · `gmail/messages/?q=` · `gmail/import/`.
Account: `notifications/` (+`/<id>/read/`, `/read-all/`) · `profile/` (GET/POST incl. photo) · `password-change/` · `set-password/` · `export/` (ZIP download) · `delete-account/`.

Rebuilding the frontend after editing `web/src`: `cd web && npm install && npm run build` (output lands in `static/app/`).
