"""OCR pipeline orchestration (PRD 4.5.2 steps 6-8, 4.6).

Reads the preserved original, preprocesses a throwaway variant, runs the
engine, extracts candidate fields with deterministic rules and stores the
raw output in EvidenceExtraction — separate from any confirmed record.
Failures are recorded, never hidden, and leave the item retryable.
"""
import logging

from .engines import EngineUnavailable, get_engine
from .extraction import extract_fields
from .structured import qr_fields
from .preprocess import load_image, preprocess_image

# OCRia is robust to raw pixels: warp + contrast only (~0.3 s). Full pipeline is the retry.
FAST_OPTIONS = {"deskew": False, "denoise": False, "threshold": False, "upscale": False}
FAST_MIN_FIELDS = 4

logger = logging.getLogger(__name__)

IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")


def _extract_pdf_text(path):
    """Text-layer extraction for born-digital PDFs (e-invoices). Pure local."""
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise EngineUnavailable(
            "PDF text extraction needs pypdf (see requirements.txt)."
        ) from exc
    reader = PdfReader(str(path))
    pages = []
    for page in reader.pages:
        pages.append(page.extract_text() or "")
    return "\n".join(pages)


def _render_pdf_pages(path, max_pages=3, scale=2.0):
    """Render scanned-PDF pages to BGR numpy images for OCR.

    Uses pypdfium2 (a local PDF renderer — no poppler/system dependency).
    Returns [] when the library is unavailable or rendering fails, so the
    caller can fall back to the honest FAILED path.
    """
    try:
        import cv2
        import numpy as np
        import pypdfium2 as pdfium
    except ImportError:
        return []
    try:
        pdf = pdfium.PdfDocument(str(path))
    except Exception:
        return []
    images = []
    try:
        for index in range(min(len(pdf), max_pages)):
            page = pdf[index]
            bitmap = page.render(scale=scale)
            if hasattr(bitmap, "to_pil"):
                pil_image = bitmap.to_pil().convert("RGB")
                array = np.array(pil_image)
            else:
                array = np.asarray(bitmap)
                if array.ndim == 2:
                    array = cv2.cvtColor(array, cv2.COLOR_GRAY2RGB)
            images.append(cv2.cvtColor(array, cv2.COLOR_RGB2BGR))
            page.close()
    except Exception:
        return images
    finally:
        pdf.close()
    return images


def process_evidence_item(item, engine_name=None, preprocess_options=None):
    """Run processing for one EvidenceItem. Returns the EvidenceExtraction."""
    from evidence.models import EvidenceExtraction

    item.transition("PROCESSING")
    attachment = item.attachments.order_by("id").first()

    engine_label = "none"
    engine_version = ""
    metadata = {"preprocess_options": preprocess_options or {}}
    structured, structured_conf = {}, {}
    try:
        if item.raw_text and not attachment:
            raw_text = item.raw_text
            engine_label = "pasted-text"
        elif attachment is None:
            raise EngineUnavailable("Evidence has no file and no pasted text to process.")
        elif attachment.file_name.lower().endswith(".txt"):
            with attachment.original_file.open("rb") as fh:
                raw_text = fh.read().decode("utf-8", errors="replace")
            engine_label = "text-file"
        elif attachment.file_name.lower().endswith(".pdf"):
            raw_text = _extract_pdf_text(attachment.original_file.path)
            engine_label = "pdf-text"
            if not raw_text.strip():
                # Scanned PDF (no text layer): render pages and image-OCR them.
                pages = _render_pdf_pages(attachment.original_file.path)
                if not pages:
                    raise EngineUnavailable(
                        "This PDF has no embedded text layer and its pages could not "
                        "be rendered for OCR. Upload a photo/screenshot of the receipt, "
                        "or enter the details manually."
                    )
                engine = get_engine(engine_name)
                engine_label = f"{engine.name} (pdf-render)"
                engine_version = str(engine.version)
                metadata["pdf_pages_rendered"] = len(pages)
                raw_text = "\n".join(engine.run(page) for page in pages)
        elif attachment.file_name.lower().endswith(IMAGE_EXTENSIONS):
            engine = get_engine(engine_name)
            engine_label = engine.name
            engine_version = str(engine.version)
            try:
                image = load_image(attachment.original_file.path)
                fast = engine.name == "ocria-nano" and not preprocess_options
                processed, metadata = preprocess_image(image, FAST_OPTIONS if fast else preprocess_options)
            except ValueError as exc:
                raise EngineUnavailable(str(exc)) from exc
            metadata["preprocess_options"] = preprocess_options or {}
            structured, structured_conf = qr_fields(image)
            if structured:
                metadata["structured_source"] = sorted(structured)
            if {"invoice_number", "purchase_date", "total"} <= set(structured):
                raw_text = ""  # QR carried the essentials: skip OCR entirely
            else:
                raw_text = engine.run(processed)
            if fast and raw_text and len(extract_fields(raw_text)[0]) < FAST_MIN_FIELDS:
                # Fast pass looked weak: retry once with the full pipeline.
                processed, retry_meta = preprocess_image(image)
                metadata.update(retry_meta, fast_pass_retried=True)
                raw_text = engine.run(processed)
        else:
            raise EngineUnavailable(f"Unsupported file type for OCR: {attachment.file_name}")

        data, confidence = extract_fields(raw_text)
        data.update(structured)  # QR/barcode values are exact; they win over OCR
        confidence.update(structured_conf)
        extraction = EvidenceExtraction.objects.create(
            evidence_item=item,
            extraction_engine=engine_label,
            engine_version=engine_version,
            extraction_status="SUCCESS" if data else "PARTIAL",
            raw_ocr_text=raw_text,
            extracted_data=data,
            confidence_data=confidence,
            preprocessing_metadata=metadata,
        )
        item.transition("NEEDS_REVIEW")
        return extraction
    except EngineUnavailable as exc:
        EvidenceExtraction.objects.create(
            evidence_item=item,
            extraction_engine=engine_label,
            engine_version=engine_version,
            extraction_status="FAILED",
            raw_ocr_text="",
            extracted_data={},
            confidence_data={},
            preprocessing_metadata=metadata,
            error_message=str(exc),
        )
        item.transition("FAILED")
        logger.info("OCR processing failed for evidence %s: %s", item.pk, exc)
        return item.extractions.order_by("-created_at").first()
