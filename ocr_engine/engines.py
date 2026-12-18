"""OCR engine adapters (PRD 4.6.1).

PaddleOCR is primary; Tesseract secondary. Both are lazy-imported: if an
engine (or its binary/models) is unavailable, EngineUnavailable is raised
so the pipeline records an honest FAILED extraction instead of inventing
text (PRD 4.6.7).
"""
import os
import shutil
import threading

from django.conf import settings

# Must be set before paddlex/paddleocr is first imported anywhere (the
# decision is latched at import). Workaround for a oneDNN/PIR crash on
# some Windows CPUs: ConvertPirAttribute2RuntimeAttribute NotImplemented.
os.environ.setdefault("PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT", "0")


class EngineUnavailable(Exception):
    pass


def _lines_from_paddle_result(result):
    """Normalise PaddleOCR v2 (`ocr()`) and v3 (`predict()`) outputs.

    v3: predict() returns a list of OCRResult (dict subclass) each with
    ``rec_texts`` — note attribute access may not work, use keys.
    v2: [page][line][box, (text, conf)] nested lists.
    """
    if result is None:
        return []
    # Dict-like single result (v3 OCRResult)
    if isinstance(result, dict) or hasattr(result, "keys"):
        try:
            rec_texts = result.get("rec_texts")  # type: ignore[attr-defined]
        except Exception:
            rec_texts = None
        if rec_texts is None:
            try:
                rec_texts = result["rec_texts"]  # type: ignore[index]
            except Exception:
                rec_texts = None
        if rec_texts is None:
            return []
        if isinstance(rec_texts, (list, tuple)):
            return [str(t) for t in rec_texts]
        return [str(rec_texts)]
    if isinstance(result, (list, tuple)):
        if not result:
            return []
        first = result[0]
        # v3: list of OCRResult dicts
        if isinstance(first, dict) or hasattr(first, "keys"):
            lines = []
            for item in result:
                lines.extend(_lines_from_paddle_result(item))
            return lines
        # v2 nested pages
        lines = []
        try:
            for page in result:
                if not page:
                    continue
                for entry in page:
                    if not entry:
                        continue
                    payload = entry[1]
                    if isinstance(payload, (list, tuple)) and payload:
                        lines.append(str(payload[0]))
                    elif isinstance(payload, str):
                        lines.append(payload)
        except (TypeError, IndexError):
            return lines
        return lines
    # Last resort: object with rec_texts attribute
    rec_texts = getattr(result, "rec_texts", None)
    if rec_texts:
        return [str(t) for t in rec_texts] if isinstance(rec_texts, (list, tuple)) else [str(rec_texts)]
    return []


class PaddleOCREngine:
    name = "paddleocr"
    _instance = None

    @classmethod
    def _get(cls):
        if cls._instance is None:
            # Workaround: paddlex's oneDNN/MKLDNN path crashes on some
            # Windows CPUs (PIR ConvertPirAttribute2RuntimeAttribute).
            # Disabling MKLDNN-by-default keeps CPU inference stable;
            # harmless where the path already works.
            import os

            os.environ.setdefault("PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT", "0")
            try:
                from paddleocr import PaddleOCR
            except ImportError as exc:
                raise EngineUnavailable(
                    "PaddleOCR is not installed. Install requirements-ocr.txt, "
                    "or choose the Tesseract engine."
                ) from exc
            try:
                # PaddleOCR v3 constructor
                cls._instance = PaddleOCR(lang="en")
            except (TypeError, ValueError):
                try:
                    # PaddleOCR v2 constructor
                    cls._instance = PaddleOCR(use_angle_cls=True, lang="en", show_log=False)
                except (TypeError, ValueError):
                    cls._instance = PaddleOCR(use_angle_cls=True, lang="en")
        return cls._instance

    def run(self, image):
        ocr = self._get()
        if getattr(image, "ndim", 3) == 2:
            import cv2

            image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        if hasattr(ocr, "predict"):
            result = ocr.predict(image)
            # v3 may yield a generator/iterator of results; materialise it.
            if not isinstance(result, (list, dict)) and hasattr(result, "__iter__"):
                result = list(result)
            return "\n".join(_lines_from_paddle_result(result))
        result = ocr.ocr(image, cls=True)
        return "\n".join(_lines_from_paddle_result(result))

    @property
    def version(self):
        try:
            import paddleocr

            return getattr(paddleocr, "__version__", "unknown")
        except Exception:
            return "unknown"


class TesseractEngine:
    name = "tesseract"

    def run(self, image):
        try:
            import pytesseract
        except ImportError as exc:
            raise EngineUnavailable("pytesseract is not installed.") from exc
        cmd = getattr(settings, "SEALIT_TESSERACT_CMD", "") or shutil.which("tesseract")
        if not cmd:
            raise EngineUnavailable(
                "Tesseract binary not found. Install Tesseract OCR locally "
                "(or set SEALIT_TESSERACT_CMD)."
            )
        pytesseract.pytesseract.tesseract_cmd = cmd
        try:
            return pytesseract.image_to_string(image)
        except Exception as exc:
            raise EngineUnavailable(f"Tesseract failed: {exc}") from exc

    @property
    def version(self):
        return "tesseract (wrapper pytesseract)"


class OcriaEngine:
    """LlamaIndex OCRia-nano-1 via LiteParse (`pip install liteparse`, then
    `lit models pull ocria-nano`). CPU-only; the parser is kept warm
    in-process, since starting it per image dominates the runtime."""

    name = "ocria-nano"
    _parser = None
    _lock = threading.Lock()

    @classmethod
    def _get(cls):
        with cls._lock:
            if cls._parser is None:
                try:
                    from liteparse import LiteParse
                except ImportError as exc:
                    raise EngineUnavailable(
                        "liteparse is not installed (pip install liteparse && lit models pull ocria-nano)."
                    ) from exc
                try:
                    cls._parser = LiteParse(ocr_backend="ocria-nano", quiet=True)
                except Exception as exc:
                    raise EngineUnavailable(f"ocria-nano failed to load: {exc}") from exc
        return cls._parser

    def run(self, image):
        import tempfile

        import cv2

        parser = self._get()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "in.png")
            cv2.imwrite(path, image)
            try:
                result = parser.parse(path)
            except Exception as exc:
                raise EngineUnavailable(f"ocria-nano failed: {exc}") from exc
        return "\n".join(page.text for page in result.pages)

    @property
    def version(self):
        return "ocria-nano-1 (liteparse)"


def get_engine(name=None):
    name = (name or getattr(settings, "SEALIT_OCR_PRIMARY", "auto") or "auto").lower()
    if name == "paddle":
        return PaddleOCREngine()
    if name == "tesseract":
        return TesseractEngine()
    if name in ("ocria", "ocria-nano"):
        return OcriaEngine()
    # auto: Paddle first, Tesseract second — availability checked at run time.
    try:
        import paddleocr  # noqa: F401

        return PaddleOCREngine()
    except ImportError:
        return TesseractEngine()
