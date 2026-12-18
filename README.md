# Sealit

**Personal Product Ownership and Lifecycle Management** — a self-hosted Django web app giving every physical product a persistent, portable digital passport: purchase, invoice evidence, warranty, repairs and ownership history in one user-controlled registry. Receipts are processed **locally** with OpenCV + OCRia-nano (PaddleOCR/Tesseract alternatives) and deterministic extraction rules; a human reviews and confirms everything before it is saved. No paid cloud or AI services.

## Deploy (Docker — recommended)

```bash
cp .env.example .env     # fill DJANGO_SECRET_KEY, POSTGRES_PASSWORD, SEALIT_TOKEN_KEY,
                         # DJANGO_ALLOWED_HOSTS=your.domain, DJANGO_CSRF_TRUSTED_ORIGINS=https://your.domain
docker compose up -d --build
```

Starts PostgreSQL, the web app (gunicorn + WhiteNoise), an **OCR worker** (receipts are queued and processed in the background, so uploads never block) and a daily **reminder scheduler**. Put a TLS proxy (Caddy/nginx) in front of port 8000 and set `DJANGO_BEHIND_PROXY=1`. The app refuses to start in production without `DJANGO_SECRET_KEY`. Health probe: `/health/`.

## Local development

```bash
python -m venv .venv && source .venv/bin/activate    # Windows: py -m venv .venv ; .venv\Scripts\activate
pip install -r requirements.txt
echo "DJANGO_DEBUG=1" > .env                         # dev mode: debug, built-in dev key, any host
python manage.py migrate && python manage.py runserver
```

Open http://127.0.0.1:8000/ → create an account (or use Sign in with Google) → add a product or scan a receipt in the Evidence Inbox.

The React frontend is prebuilt in `static/app/`. After editing `web/src`, rebuild with `cd web && npm install && npm run build`. In dev, OCR runs when you press "Run OCR"; set `SEALIT_OCR_ASYNC=1` and run `python manage.py process_evidence_queue --watch` to mimic production.

- Initial categories are seeded by migration.
- OCR engine: the Docker image bundles **OCRia-nano-1** (`SEALIT_OCR_ENGINE=ocria-nano`). Outside Docker: `pip install -r requirements-ocria.txt && lit models pull ocria-nano` (~110 MB, CPU only). Check its model license for your use. Alternatives: PaddleOCR (`requirements-ocr.txt`) or Tesseract. Invoice QR codes, email order data and PDF text layers are read without OCR.
- Optional Gmail: `pip install -r requirements-gmail.txt` — see `docs/GMAIL_INTEGRATION.md`.
- Reminders outside Docker: schedule `python manage.py generate_reminders` daily.
- Security checklist: `docs/SECURITY.md`; run `python manage.py check --deploy` against your production env.

## Tests

```powershell
python manage.py test
```

## Docs

`docs/` — PRD traceability, architecture, database schema, user workflows, security, OCR pipeline (+benchmark), Gmail integration, routes, testing, implementation status, decisions. Start with `docs/AUDIT_PHASE0.md` and `docs/IMPLEMENTATION_STATUS.md`.

## Stack

Python 3.13 · Django 5.2 (modular monolith + JSON API) · React 19 SPA (Vite, Motion) · SQLite (PostgreSQL-ready ORM) · OpenCV · OCRia-nano/PaddleOCR/Tesseract adapters · ReportLab PDFs · cryptography (Fernet) · Gmail API + Google sign-in (optional).

## React app (`/app/`)

A React + Vite SPA (no SSR) lives in `web/` and talks to the small JSON API in `api/`
(session auth + CSRF, same origin). The build is committed to `static/app/`, so deploys need no Node.
To change it: `cd web && npm install && npm run build` (or `npm run dev`, which proxies `/api`).
Currently covers sign-in, Today, Products (list, search, quick add, detail) and Warranties;
other screens remain in the classic server-rendered UI.
