# OCR pipeline

Local-only document processing (PRD §4.6, §10, §11.5). No cloud OCR, no paid or AI APIs anywhere in the path.

## Flow
1. Validate upload (extension + magic bytes + size) — `evidence.services.validate_upload`.
2. Preserve the original in private storage (SHA-256 recorded).
3. Structured sources first (`ocr_engine.structured`): QR codes and barcodes on the image (Aruco-based detector, 2× retry) — GST e-invoice QR (invoice number/date/total/GSTIN; signature **not** verified), UPI payment QR (retailer, weaker total), GS1 Digital Link / element strings, product URLs with `sn`/`serial`/`imei`, bare IMEI (Luhn-checked). If invoice number, date and total all come from a QR, OCR is skipped. Structured values override OCR values.
4. OpenCV preprocessing on an in-memory variant (`ocr_engine.preprocess`): grayscale → quality assessment → perspective warp → **text-angle deskew** (rows-profile search on a small copy, paper-only mask so a dark table doesn't count, ±45°, ~20 ms) → median denoise → CLAHE → upscale small images → adaptive threshold. Each step is an option; the review screen's Retry can toggle them. 90°/180° turns are left to the engine (a line-structure test was ambiguous on dense text).
5. Engine run (`ocr_engine.engines`), chosen by `SEALIT_OCR_ENGINE`: `ocria-nano` (LlamaIndex OCRia-nano-1 via LiteParse, kept warm in-process, CPU), `paddle`, `tesseract`, or `auto` (paddle, else tesseract). With `ocria-nano` the first pass is the fast one (warp + deskew + contrast, no threshold/upscale); if it extracts fewer than 4 of the key fields, the full pipeline runs once more (`fast_pass_retried` in the metadata). Missing engine ⇒ recorded `FAILED` extraction with a human-readable reason — never invented text.
6. Deterministic extraction (`ocr_engine.extraction`): labelled regexes for invoice/order numbers, dates (8 formats), subtotal/tax/discount/delivery/total, currency codes/symbols, serial numbers, trailing-price line items; repairs split decimals (`12 .50`), tax lines with a percentage, and a malformed total that is a prefix of subtotal+tax−discount+delivery. Confidence is a routing hint (labelled 0.9 / pattern 0.6 / heuristic 0.4), explicitly not correctness proof.
7. Born-digital PDFs: embedded text layer via `pypdf` (engine `pdf-text`). Scanned PDFs (no text layer): pages rendered locally via `pypdfium2` (up to 3 pages at 2× scale) and fed through the same image-OCR engine (`<engine> (pdf-render)`); if rendering is unavailable the item fails honestly with guidance.

## Quality assessment
Blur (Laplacian variance), brightness, contrast, resolution measured before/after; warnings shown in the evidence detail. Low quality never rejects a document (§4.6.3).

## Benchmarking (§10)
`python scripts/ocr_benchmark.py [--engine paddle|tesseract|auto] [--samples N]` renders labelled synthetic receipts, applies controlled degradations (blur/fade/low-res/rotate/shadow/noise), runs the real pipeline and reports per-variant field accuracy, total-field CER and sec/image. No universal accuracy target is claimed; evaluate on your corpus. For SROIE/CORD: keep images + same-stem ground-truth `.txt` and extend the script's dataset loader — engine/preprocessing/extraction code paths stay identical.

Record with any benchmark run: engine + model versions, preprocessing options, hardware, dataset name/version + licence, and the seed (script-fixed for degradations).

## Installing PaddleOCR (optional alternative)
`pip install -r requirements-ocr.txt` (paddleocr + paddlepaddle). This is a large download and PaddleOCR fetches its recognition models on first use. The app runs correctly without it (text/PDF extraction + manual review), and the UI states plainly when an engine is unavailable.

Verified locally with **paddleocr 3.8.0 / paddlepaddle 3.3.1** (PP-OCRv6 medium models, CPU): the adapter handles the v3 `predict()` API (list of `OCRResult` dicts with `rec_texts`) and sets `PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT=0` at import, which works around a oneDNN/PIR `ConvertPirAttribute2RuntimeAttribute` crash seen on this Windows CPU. Observed benchmark (`scripts/ocr_benchmark.py`, synthetic labelled receipts, 1 sample/variant): clean 1.00, blurred 0.75, faded 1.00, low-res 0.00, rotated 0.50, shadow 1.00, noisy 1.00 field accuracy; ~20 s/image. Treat as a smoke result for the pipeline, not a quality claim — measure on your own corpus (§10).

## OCRia-nano-1 (measured here, synthetic only)
`pip install -r requirements-ocria.txt && lit models pull ocria-nano` (~110 MB). License: modified Open RAIL-M (reported as free under $2M revenue/funding; check it before deploying). Measured on a PIL-rendered receipt harness (flat, table, rotated 8°/25°/90°/180°, perspective, shadow, blur, dark, low-res, JPEG; a few receipts per scene), this container's CPU:

| Pipeline | Mean field score | Time per receipt |
|---|---|---|
| Tesseract, default config | 0.589 | not timed |
| OCRia, one process per image | 0.958 | ~2.0 s |
| OCRia, warm in-process | 0.958 | ~1.0 s |
| OCRia, warm + fast pass + text-angle deskew | 0.993 | 0.4–0.8 s |

Not real phone photos (no glare/crumples/handwriting), so treat these as a regression baseline, not an accuracy claim. A 4B-parameter model (OCRia-1) was ruled out as too heavy for CPU; the design goal is to need OCR less (structured sources above), not a bigger model.
