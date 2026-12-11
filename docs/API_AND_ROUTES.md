# Routes

Sealit is server-rendered (no REST API in this iteration, per PRD §6.4). All private routes require login and scope queries to the current user. Names below are Django `url_name:app` references.

## Auth & account (`accounts/`)
| Route | Name | Purpose |
|---|---|---|
| `accounts/register/` | `accounts:register` | Register (AUTH-01) |
| `accounts/login/` · `logout/` | `accounts:login/logout` | Session auth |
| `accounts/password-reset/...` | `accounts:password_reset*` | Django password reset flow |
| `accounts/settings/` | `accounts:profile` | Profile + notification prefs |
| `accounts/settings/password/` | `accounts:password_change` | Change password |
| `accounts/settings/export/` | `accounts:export` | ZIP/JSON data export |
| `accounts/settings/delete/` (+`/confirm/`) | `accounts:delete_account_page/_account` | Account deletion |

## Dashboard
`/` → `dashboard:home` — counts, expiring warranties, missing-info products, recent items, quick actions.

## Products (`products:…`)
`""` list (q/category/status, paginated) · `add/` · `<pk>/` detail (tabs-as-sections: overview, identifiers, purchase, documents, warranty, service, ownership, events) · `<pk>/edit/` · `<pk>/archive|restore/` (POST) · `<pk>/photo/` (owner-only file) · `<pk>/identifiers/add|/<id>/delete/` · `<pk>/events/add/`

## Purchases (`purchases:…`)
`""` list (search retailer/invoice/order) · `add/` · `<pk>/` detail · `<pk>/edit/` — create/edit use an inline formset for items with owner-scoped product choices.

## Evidence (`evidence:…`)
`""` list (status tabs + search) · `add/` (files and/or pasted text) · `<pk>/` detail · `<pk>/process/` (POST: run/retry OCR, engine + threshold options) · `<pk>/review/` (split-screen accept/reject) · `<pk>/classify/` · `<pk>/associate/` · `<pk>/associations/<id>/remove/` · `<pk>/files/<id>/` (owner-only download; `?inline=1` for preview) · `<pk>/delete/`

## Warranties (`warranties:…`)
`""` warranty centre (status/type/search filters) · `add/?product=` · `<pk>/` detail · `<pk>/edit/` · `<pk>/claims/add/` · `<pk>/claims/<id>/edit/`

## Servicing (`servicing:…`)
`""` list (product + text filters) · `add/?product=` · `<pk>/edit/` · `<pk>/delete/` (POST)

## Ownership (`ownership:…`)
`""` all events · `add/?product=` · `product/<pk>/` timeline

## Passports (`passports:…`)
`<pk>/` passport page · `<pk>/pdf/` section picker + PDF generation (POST)

## Sharing (`sharing:…`)
`""` manage (create link / share to user, list + revoke) · `links/<pk>/revoke/` · `shares/<pk>/revoke/` · `shared-with-me/<pk>/…` recipient passport/files/image · `link/<token>/…` public passport, password gate, per-file downloads, product image

## Gmail (`integrations:…`)
`""` status · `connect/` · `callback/` · `disconnect/` (POST) · `messages/` list+search · `import/` (POST selected)

## Notifications (`notifications:…`)
`""` list · `<pk>/read/` · `read-all/` — plus management command `generate_reminders`.

## Admin
`/admin/` — operators only; Gmail credential material is excluded from admin forms entirely.
