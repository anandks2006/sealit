# OCR pipeline

Local-only document processing (PRD §4.6, §10, §11.5). No cloud OCR, no paid or AI APIs anywhere in the path.

## Flow
1. Validate upload (extension + magic bytes + size) — `evidence.services.validate_upload`.
2. Preserve the original in private storage (SHA-256 recorded).
3. OpenCV preprocessing on an in-memory variant (`ocr_engine.preprocess`): grayscale → quality assessment → deskew (small angles) → median denoise → CLAHE contrast → upscale small images → adaptive threshold. Each step is an independent function; the review screen's Retry can toggle thresholding.
4. Engine run (`ocr_engine.engines`): **PaddleOCR primary**, Tesseract secondary (binary required), automatic fallback order paddle→tesseract. Missing engine ⇒ recorded `FAILED` extraction with a human-readable reason — never invented text.
5. Deterministic extraction (`ocr_engine.extraction`): labelled regexes for invoice/order numbers, dates (8 formats), subtotal/tax/discount/delivery/total, currency codes/symbols, serial numbers, trailing-price line items. Confidence is a routing hint (labelled 0.9 / pattern 0.6 / heuristic 0.4), explicitly not correctness proof.
6. Born-digital PDFs: embedded text layer via `pypdf` (engine `pdf-text`). Scanned PDFs (no text layer): pages rendered locally via `pypdfium2` (up to 3 pages at 2× scale) and fed through the same image-OCR engine (`<engine> (pdf-render)`); if rendering is unavailable the item fails honestly with guidance.

## Quality assessment
Blur (Laplacian variance), brightness, contrast, resolution measured before/after; warnings shown in the evidence detail. Low quality never rejects a document (§4.6.3).

## Benchmarking (§10)
`python scripts/ocr_benchmark.py [--engine paddle|tesseract|auto] [--samples N]` renders labelled synthetic receipts, applies controlled degradations (blur/fade/low-res/rotate/shadow/noise), runs the real pipeline and reports per-variant field accuracy, total-field CER and sec/image. No universal accuracy target is claimed; evaluate on your corpus. For SROIE/CORD: keep images + same-stem ground-truth `.txt` and extend the script's dataset loader — engine/preprocessing/extraction code paths stay identical.

Record with any benchmark run: engine + model versions, preprocessing options, hardware, dataset name/version + licence, and the seed (script-fixed for degradations).

## Installing the primary engine
`pip install -r requirements-ocr.txt` (paddleocr + paddlepaddle). This is a large download and PaddleOCR fetches its recognition models on first use. The app runs correctly without it (text/PDF extraction + manual review), and the UI states plainly when an engine is unavailable.

Verified locally with **paddleocr 3.8.0 / paddlepaddle 3.3.1** (PP-OCRv6 medium models, CPU): the adapter handles the v3 `predict()` API (list of `OCRResult` dicts with `rec_texts`) and sets `PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT=0` at import, which works around a oneDNN/PIR `ConvertPirAttribute2RuntimeAttribute` crash seen on this Windows CPU. Observed benchmark (`scripts/ocr_benchmark.py`, synthetic labelled receipts, 1 sample/variant): clean 1.00, blurred 0.75, faded 1.00, low-res 0.00, rotated 0.50, shadow 1.00, noisy 1.00 field accuracy; ~20 s/image. Treat as a smoke result for the pipeline, not a quality claim — measure on your own corpus (§10).
