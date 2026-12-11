# Sealit — Product Requirements (v1.0)

Authoritative source: *Sealit PRD v1.0 — "Approved product direction — ready for implementation planning"* (supplied by the product owner, 2026-12-11). This file is the in-repo traceability summary; section numbers (§) refer to that document.

**Product:** personal, retailer-independent product ownership & lifecycle management. One persistent, user-controlled digital record per physical product; evidence, purchases, warranties, services and ownership events attach to it. Local OCR (OpenCV + PaddleOCR primary, Tesseract secondary), deterministic extraction, human review before anything is confirmed. Gmail API OAuth 2.0 optional. Self-hosted, no paid cloud/AI dependencies.

**Normative rules honoured throughout (§14):** product ≠ purchase; purchases hold many items/products; products may lack purchase/invoice/serial; evidence and OCR never auto-confirm; user corrections preserved; ownership history never silently overwritten; sharing ≤ selected sections/files and revocable; originals preserved; missing stays missing; core works without Gmail and without any paid/external AI service.

**Traceability:** requirements AUTH/DASH/PROD/PUR/EVID/WAR/SERV/OWN/PASS/SHARE/SEARCH/NOTIF map to the apps and routes documented in `API_AND_ROUTES.md`; architecture in `ARCHITECTURE.md`; per-phase completion status in `IMPLEMENTATION_STATUS.md`.
