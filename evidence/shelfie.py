"""Shelfie scan: one photo of a shelf/box -> many identifier candidates.

Two passes, both local:
1. Barcode/QR decode (OpenCV detectors) when available — exact values.
2. OCR (existing engine + preprocessing) + deterministic identifier rules
   for printed serial labels.
Results are candidates only — the user ticks/renames them in the UI and
creation is a separate, explicit bulk-create call.
"""
import logging

logger = logging.getLogger(__name__)


def _decode_barcodes(image):
    values = []
    try:
        import cv2

        if hasattr(cv2, "barcode_BarcodeDetector"):
            detector = cv2.barcode_BarcodeDetector()
            try:
                ok, decoded_info, _points, _straight = detector.detectAndDecodeMulti(image)
                if ok:
                    values += [v for v in decoded_info if v]
            except Exception:
                pass
        qr = cv2.QRCodeDetector()
        try:
            ok, infos = qr.detectAndDecodeMulti(image)
            if ok:
                values += [v for v in infos if v]
        except Exception:
            pass
        single_data, _points, _straight = qr.detectAndDecode(image)
        if single_data:
            values.append(single_data)
    except Exception:
        logger.debug("barcode decode unavailable/failed", exc_info=True)
    return values


def scan_image_bytes(data, engine=None):
    """Return identifier candidates for one image's bytes."""
    import cv2
    import numpy as np

    from ocr_engine.engines import EngineUnavailable, get_engine
    from ocr_engine.extraction import extract_identifiers
    from ocr_engine.preprocess import preprocess_image

    image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Could not read that image.")

    candidates = {}
    for value in _decode_barcodes(image):
        digits = "".join(ch for ch in value if ch.isdigit())
        if len(digits) in (8, 12, 13, 14):
            candidates[("BARCODE", digits)] = {
                "type": "BARCODE", "value": digits, "label_line": value, "confidence": 0.98}
        elif len(value) >= 6:
            candidates[("SERIAL", value.upper())] = {
                "type": "SERIAL", "value": value, "label_line": value, "confidence": 0.95}

    engine = engine or get_engine()
    try:
        processed, _meta = preprocess_image(image)
        text = engine.run(processed)
    except EngineUnavailable:
        text = ""
    for cand in extract_identifiers(text):
        key = (cand["type"], cand["value"].upper())
        if key not in candidates:
            candidates[key] = cand
    return sorted(candidates.values(), key=lambda c: -c["confidence"])
