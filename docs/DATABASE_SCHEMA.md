# Database schema

SQLite for initial development; all models use portable ORM types for a future PostgreSQL migration (PRD §6.6). Migrations live in each app's `migrations/` package (`0001_initial`, evidence/ownership have `0002_initial` for cross-app FKs; catalog `0002_seed_categories` seeds the initial category list).

## Entities (PRD §5)

| Model | App | Notes |
|---|---|---|
| `User` (custom, email login) | accounts | `display_name`, `preferred_currency`, `preferred_date_format`, `timezone_name`, `profile_photo`, notification prefs, `is_active` |
| `ProductCategory` | catalog | `name` unique, `slug` unique auto-generated |
| `Product` | products | owner, category (nullable), identity fields, private `image`, `acquisition_type`, `acquisition_date`, `current_status`, `archived_at` |
| `ProductIdentifier` | products | type + value; **no global uniqueness** (duplicates warn only) |
| `ProductEvent` | products | generic lifecycle events + JSON metadata |
| `Purchase` | purchases | retailer/invoice/order/date/money breakdown/source; incomplete rows allowed |
| `PurchaseItem` | purchases | nullable product FK; `line_total` computed when blank; product must share purchase owner |
| `EvidenceItem` | evidence | source, evidence type, raw text, `processing_status` state machine, `duplicate_of` |
| `EvidenceAttachment` | evidence | private file, original name, size, SHA-256 checksum |
| `EvidenceExtraction` | evidence | engine/version, raw OCR text, extracted/confidence/preprocessing JSON, error, `confirmed_at` |
| `EvidenceAssociation` | evidence | exactly one of product/purchase/warranty/service_record FKs; unique per (evidence, target, type); same-owner validated |
| `Warranty` | warranties | coverage fields; status calculated (see ARCHITECTURE) |
| `WarrantyClaim` | warranties | separate claim records; product must match warranty's product |
| `ServiceRecord` | servicing | full service fields; optional claim link (same product enforced) |
| `OwnershipEvent` | ownership | append-only; `confirmation_status` distinguishes user-recorded from verified |
| `PassportShare` | sharing | recipient user/email, section permissions, explicit `document_ids`, status/revoked_at |
| `ShareLink` | sharing | `token_hash` (unique), permissions, `document_ids`, optional password hash/expiry/max_views, view_count, status |
| `GmailConnection` | integrations | encrypted credentials (never exposed), scopes, status, sync timestamps |
| `EmailImport` | integrations | unique (connection, gmail_message_id) — the dedupe guarantee |
| `Notification` | notifications | type, related object ref, `dedup_key` unique per user (idempotent reminders) |
| `ClaimUpdate` | warranties | claim timeline entry: status change and/or note |
| `HouseholdMember` | accounts | owner → member access (INVITED/ACTIVE), unique pair, not self |
| `MaintenanceTask` | servicing | recurring chore: interval_days, next_due, last_done; done → ServiceRecord |
| `AuditEvent` | audit | user, action, object type/id, sanitised JSON metadata |

## Deletion semantics

- Products are **archived**, not hard-deleted (PROD-10).
- Evidence deletion (explicit, confirmed) removes files + row + associations.
- Account deletion removes private files first, then cascades the user (products, purchases, evidence, shares, Gmail connection, notifications) — see `accounts.views.delete_account`.

Added columns: `WarrantyClaim.follow_up_on`; `Purchase.return_by`; `Product.manual_url`, `Product.support_url`; `Notification.emailed_at/email_attempts/email_error` (delivery tracking, retried up to 5×) and type `RETURN_WINDOW`; `ProductIdentifier` types BARCODE/QR/IMEI are filled from scans.
