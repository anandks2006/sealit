# Gmail integration

Optional, user-authorised evidence source (PRD §4.14). The core application is fully usable without it.

## How the credentials work (two levels — both proper OAuth)
- **App client (once, by a staff user):** Google issues one OAuth *app* client (Client ID + Secret) identifying Sealit. Sealit stores the secret **Fernet-encrypted in the database** (`integrations.GoogleAppConfig`), entered via the staff-only form on the Gmail settings page or Django admin (write-only field). No plaintext `.env` file is required; `GOOGLE_CLIENT_ID`/`GOOGLE_CLIENT_SECRET` env vars remain an optional fallback. `SEALIT_TOKEN_KEY` (the encryption key itself) stays in the environment — rotating it invalidates stored secrets/tokens (everyone reconnects/re-saves).
- **Per-user connection (each user):** every Sealit user connects *their own* Google account through the standard consent flow ("Connect Gmail") — read-only scope, `state`-verified callback, per-user refresh tokens encrypted at rest. Nobody shares anybody else's credentials.

## Sign in with Google (authentication — separate from Gmail data access)
The login/register pages have a **Sign in with Google** button: tap → Google account chooser (`prompt=select_account`, OpenID Connect scopes `openid email profile`, no mailbox access) → verified claims → find-or-create the Sealit user by verified email → session login. Registering this flow needs a second redirect URI on the same OAuth client: `https://<your-host>/accounts/google/callback/`. Unverified emails are refused; an existing password account with the same verified email is linked (signed in as that user). Gmail *data* access remains a separate, explicit per-user consent ("Connect Gmail") — sign-in never silently grants mailbox access.

## Operator setup (one-time)
1. `pip install -r requirements-gmail.txt`
2. In Google Cloud Console: create/select a project, enable the **Gmail API**, configure the OAuth consent screen, and create an **OAuth client ID (Web application)**.
3. Add this authorised redirect URI: `https://<your-host>/integrations/gmail/callback/` (http://localhost:8000/... for local dev). The exact URI for your current host/port is always shown on Sealit's Gmail settings page.
4. Log in as a staff user → **Gmail** page → *App OAuth credentials (staff only)* → paste Client ID + Secret → Save. Takes effect immediately (no restart, nothing plaintext on disk).
5. Note: Google may require app verification before non-test users can grant access in production; test users can be listed on the consent screen meanwhile.
6. Security: the connect flow uses an OAuth `state` value stored in the session and verified on callback; expired access tokens are refreshed with the stored refresh token and re-encrypted automatically; every save/connect/disconnect is audit-logged.

## Behaviour
- Scope requested: `https://www.googleapis.com/auth/gmail.readonly` only. Offline access with consent prompt so a refresh token is issued.
- Credentials are Fernet-encrypted at rest, server-side only; never logged or sent to the browser.
- Users search/list recent messages in Sealit, tick messages, and import. Imports create `EvidenceItem`s (source `GMAIL`, `source_reference` = Gmail message id) plus allowed attachments (same extension allow-list as manual uploads) — then flow through the normal Evidence Inbox review. Nothing auto-confirms.
- Deduplication: `unique_together(GmailConnection, gmail_message_id)` plus checksum on attachments; re-importing returns the existing evidence.
- Disconnect: best-effort token revocation at Google + local credential deletion. Expired/unreadable credentials flip the connection to `EXPIRED` with a reconnect prompt.
- Every connect/disconnect/import is audit-logged (without token material).

## Attachments and email bodies
Gmail normally returns attachments by id, not inline: listing downloads nothing; import downloads only allowed types under the size limit via `messages.attachments.get`. HTML-only emails are converted to text, and schema.org `Order` JSON-LD in the HTML is prepended as labelled lines (`ocr_engine.structured`), so those fields are read exactly without OCR. Failed imports are counted and shown. Verified with a fake Gmail API in tests only — never against a live Google account.

## Limitations (by design)
- No background sync/monitoring — imports are explicit (PRD non-goals).
- Message list shows the 20 most recent matches for the query. A blank search uses a receipt-oriented default (`receipt OR invoice OR "order confirmation" OR "your order" OR warranty`, last year).
