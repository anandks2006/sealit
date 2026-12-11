# Sealit

**Personal Product Ownership and Lifecycle Management** — a self-hosted Django web app giving every physical product a persistent, portable digital passport: purchase, invoice evidence, warranty, repairs and ownership history in one user-controlled registry. Receipts are processed **locally** with OpenCV + PaddleOCR (Tesseract fallback) and deterministic extraction rules; a human reviews and confirms everything before it is saved. No paid cloud or AI services.

## Quick start (Windows / PowerShell)

```powershell
cd Sealit
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Open http://127.0.0.1:8000/ → create an account → add a product or upload a receipt in the Evidence Inbox.

- Initial categories are seeded by migration.
- Optional primary OCR engine: `pip install -r requirements-ocr.txt` (large; app works without it, extraction from pasted text/PDF text layers always works).
- Optional Gmail: `pip install -r requirements-gmail.txt`, then set `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` — see `docs/GMAIL_INTEGRATION.md`.
- Reminders: schedule `python manage.py generate_reminders` (cron / Task Scheduler).
- Production: set `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0`, secure-cookie env flags, and a stable `SEALIT_TOKEN_KEY` (see `docs/SECURITY.md`).

## Tests

```powershell
python manage.py test
```

## Docs

`docs/` — PRD traceability, architecture, database schema, user workflows, security, OCR pipeline (+benchmark), Gmail integration, routes, testing, implementation status, decisions. Start with `docs/AUDIT_PHASE0.md` and `docs/IMPLEMENTATION_STATUS.md`.

## Stack

Python 3.13 · Django 5.2 (modular monolith, server-rendered templates) · SQLite (PostgreSQL-ready ORM) · OpenCV · PaddleOCR/Tesseract adapters · ReportLab PDFs · cryptography (Fernet) · Gmail API (optional).
