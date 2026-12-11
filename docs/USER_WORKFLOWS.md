# User workflows

## First product (2 minutes)
Register → Dashboard → **Add product** (name only is required) → optionally add identifiers (serial/IMEI/barcode), photo, category. Gifts/inherited/second-hand are acquisition types, not purchases.

## Receipt photo → confirmed purchase
Evidence Inbox → **Add evidence** (photo/PDF) → open item → **Run OCR** → **Review extracted details**: correct fields on the right, tick *Create a purchase from these details*, optionally name a new product → **Accept**. The purchase is created with detected line items; the invoice stays linked to purchase and product. Register remaining items as products and link them from the purchase edit form (or via the item's product selector).

## SMS / WhatsApp evidence
Add evidence → choose source *SMS text* or *WhatsApp export* → paste the text. Candidates are extracted immediately (no engine needed) and wait in **Needs review**.

## Gmail invoice
Settings → Gmail → Connect (Google consent, read-only) → **Choose messages** → search “invoice” → tick → Import. Messages appear in the Inbox; review as above. Re-importing the same message is a no-op.

## Warranty & claim
Product → **Add warranty** (dates may be left unknown — shown as *Unknown*, never as expired) → status calculates itself. When something breaks: **Record a claim**, update claim status as it progresses; the warranty status follows. Link the warranty certificate via Evidence associations.

## Repair
Service History → Add record (problem, diagnosis, work, parts, cost; link a claim if relevant). Chronological history shows on the product and passport.

## Gifted away / sold
Ownership → Record event (transfer/resale/donation/disposal) with previous/new owner descriptions. History is appended, never rewritten; the product's current owner follows the latest event. The other person gets no access to your account — share a passport instead if they want the history.
**To another Sealit user:** tick *Also transfer this product in Sealit* and enter their account email. They get a notification and an **Accept/Reject** decision under Ownership History; the product (with its full history) moves to them only on acceptance. You can cancel while pending.

## Background OCR processing
Operators can schedule `python manage.py process_evidence_queue --once` (cron/Task Scheduler) or run `--watch` beside the web server to drain the RECEIVED queue automatically. The manual **Run OCR** button always works too.

## Share a passport
Product → **Share…** (or Shared Passports) → pick sections (documents are opt-in per file) → create a link (optional password/expiry/max views) and copy it once, or share to a registered user's email. Revoke any time from the same page; access stops immediately.

## Passport PDF
Product → **Export PDF…** → tick sections → Generate. Produced locally.

## Reminders
Dashboard shows expiring warranties; in-app notifications + optional email (Settings toggle & days-ahead preference). Operators schedule `python manage.py generate_reminders` (cron / Task Scheduler). Each reminder is generated once per warranty+date.

## Export / delete
Settings → **Export my records (ZIP)** (JSON + original files + manifest) · **Delete my account** (type DELETE; files removed, shares revoked by cascade).
