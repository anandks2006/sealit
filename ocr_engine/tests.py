from unittest import mock

import cv2
import numpy as np
from django.test import SimpleTestCase, TestCase, override_settings

from ocr_engine.engines import EngineUnavailable, TesseractEngine, _lines_from_paddle_result
from ocr_engine.extraction import extract_fields, parse_date, parse_money
from ocr_engine.preprocess import assess_quality, preprocess_image

RECEIPT = """TechWorld Retail Ltd
Invoice No: INV-2026-0042
Date: 11/12/2026
USB-C Cable x2  499.00
Wireless Mouse  899.00
Subtotal: 1398.00
VAT: 69.90
Discount: -50.00
Delivery: 40.00
Grand Total: 1457.90 USD
S/N: AB12CD3456
"""


class ExtractionTests(SimpleTestCase):
    def test_extracts_labelled_fields(self):
        data, confidence = extract_fields(RECEIPT)
        self.assertEqual(data["invoice_number"], "INV-2026-0042")
        self.assertEqual(data["purchase_date"], "2026-12-11")
        self.assertEqual(data["total"], "1457.90")
        self.assertEqual(data["subtotal"], "1398.00")
        self.assertEqual(data["tax"], "69.90")
        self.assertEqual(data["currency"], "USD")
        self.assertEqual(data["serial_number"], "AB12CD3456")
        self.assertGreaterEqual(confidence["total"], 0.9)
        self.assertEqual(len(data["line_items"]), 2)

    def test_missing_fields_stay_missing(self):
        data, _ = extract_fields("Hello world\nsome text without numbers")
        self.assertNotIn("total", data)
        self.assertNotIn("invoice_number", data)

    def test_parse_variants(self):
        self.assertEqual(parse_date("2026-01-05"), "2026-01-05")
        self.assertEqual(parse_date("05 Jan 2026"), "2026-01-05")
        self.assertEqual(parse_money("1,234.50"), "1234.50")
        self.assertIsNone(parse_date("not a date"))


class PreprocessTests(SimpleTestCase):
    def test_pipeline_on_synthetic_document(self):
        image = np.full((400, 900, 3), 245, dtype=np.uint8)
        cv2.putText(image, "RECEIPT TOTAL 1457.90", (40, 120), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (10, 10, 10), 3)
        cv2.putText(image, "Invoice INV-1", (40, 220), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (10, 10, 10), 2)
        quality = assess_quality(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY))
        self.assertEqual(quality["width"], 900)
        processed, metadata = preprocess_image(image)
        self.assertEqual(len(processed.shape), 2)
        self.assertTrue(set(np.unique(processed)).issubset({0, 255}))
        self.assertIn("quality_before", metadata)
        self.assertIn("grayscale", metadata["operations"])

    def test_perspective_warp_applied_to_angled_document(self):
        import numpy as np
        import cv2 as _cv2

        from ocr_engine.preprocess import warp_document

        # A "page" filling most of the frame, then photographed at an angle.
        page = np.full((500, 700, 3), 250, dtype=np.uint8)
        _cv2.rectangle(page, (30, 30), (670, 470), (10, 10, 10), 8)
        _cv2.putText(page, "INVOICE TOTAL 100", (60, 200), _cv2.FONT_HERSHEY_SIMPLEX, 1.4, (10, 10, 10), 3)
        source = np.array([[0, 0], [699, 0], [699, 499], [0, 499]], dtype=np.float32)
        destination = np.array([[90, 30], [640, 90], [670, 460], [40, 420]], dtype=np.float32)
        matrix = _cv2.getPerspectiveTransform(source, destination)
        angled = _cv2.warpPerspective(page, matrix, (700, 500), borderValue=(255, 255, 255))
        gray = _cv2.cvtColor(angled, _cv2.COLOR_BGR2GRAY)
        warped, applied = warp_document(gray)
        self.assertTrue(applied)
        self.assertEqual(warped.ndim, 2)

    def test_warp_skipped_on_blank_image(self):
        import numpy as np

        from ocr_engine.preprocess import warp_document

        blank = np.full((300, 400), 255, dtype=np.uint8)
        _out, applied = warp_document(blank)
        self.assertFalse(applied)

    def test_low_quality_warns_but_does_not_reject(self):
        tiny = np.full((50, 80), 128, dtype=np.uint8)
        quality = assess_quality(tiny)
        self.assertTrue(quality["warnings"])


class PaddleResultParsingTests(SimpleTestCase):
    """Regression tests for PaddleOCR v3 result shapes (list of OCRResult dicts)."""

    def test_v3_list_of_dict_results(self):
        result = [{"rec_texts": ["Invoice INV-1", "Total 10.00"], "rec_scores": [0.9, 0.8]}]
        self.assertEqual(_lines_from_paddle_result(result), ["Invoice INV-1", "Total 10.00"])

    def test_v3_single_dict_result(self):
        self.assertEqual(_lines_from_paddle_result({"rec_texts": ["Hello"]}), ["Hello"])

    def test_v2_nested_pages(self):
        # v2 shape is [page][line][box, (text, conf)]
        page = [[(0, 0), ("Line one", 0.9)], [(0, 0), ("Line two", 0.8)]]
        self.assertEqual(_lines_from_paddle_result([page]), ["Line one", "Line two"])

    def test_empty_results(self):
        self.assertEqual(_lines_from_paddle_result(None), [])
        self.assertEqual(_lines_from_paddle_result([]), [])
        self.assertEqual(_lines_from_paddle_result([{"rec_texts": []}]), [])


class EngineAvailabilityTests(SimpleTestCase):
    @override_settings(SEALIT_TESSERACT_CMD="")
    def test_tesseract_engine_unavailable_without_binary(self):
        with mock.patch("ocr_engine.engines.shutil.which", return_value=None):
            engine = TesseractEngine()
            with self.assertRaises(EngineUnavailable):
                engine.run(np.zeros((10, 10), dtype=np.uint8))


class PipelineIntegrationTests(TestCase):
    def test_text_evidence_processing_and_failure_preserves_original(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from accounts.models import User
        from evidence.services import create_evidence
        from ocr_engine.pipeline import process_evidence_item

        user = User.objects.create_user(email="ada@example.com", password="x" * 12)

        # Pasted receipt text -> candidates extracted, NEEDS_REVIEW.
        text_item = create_evidence(user, title="SMS receipt", raw_text=RECEIPT)
        extraction = process_evidence_item(text_item)
        text_item.refresh_from_db()
        self.assertEqual(text_item.processing_status, "NEEDS_REVIEW")
        self.assertEqual(extraction.extracted_data["total"], "1457.90")

        # Plain-text file attachment -> extracted without an OCR engine.
        txt_item = create_evidence(user, title="Receipt file", uploads=[
            SimpleUploadedFile("receipt.txt", RECEIPT.encode(), content_type="text/plain")
        ])
        txt_extraction = process_evidence_item(txt_item)
        txt_item.refresh_from_db()
        self.assertEqual(txt_item.processing_status, "NEEDS_REVIEW")
        self.assertEqual(txt_extraction.extraction_engine, "text-file")
        self.assertEqual(txt_extraction.extracted_data["invoice_number"], "INV-2026-0042")

        # Corrupt PNG (magic ok, undecodable) -> FAILED, original preserved, retryable.
        png = SimpleUploadedFile("blurry.png", b"\x89PNG\r\n\x1a\n" + b"garbage", content_type="image/png")
        img_item = create_evidence(user, title="Blurry photo", uploads=[png])
        process_evidence_item(img_item)
        img_item.refresh_from_db()
        self.assertEqual(img_item.processing_status, "FAILED")
        self.assertTrue(img_item.attachments.exists())
        self.assertTrue(img_item.latest_extraction().error_message)


class ScannedPdfTests(TestCase):
    """Scanned PDFs (image-only, no text layer) are rendered and OCR'd."""

    def _scanned_pdf_bytes(self):
        import io

        import cv2
        import numpy as np
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas

        image = np.full((400, 1000, 3), 255, dtype=np.uint8)
        cv2.putText(image, "Grand Total: 1457.90 USD", (30, 120), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 3)
        ok, png = cv2.imencode(".png", image)
        assert ok
        buffer = io.BytesIO()
        pdf = canvas.Canvas(buffer)
        pdf.drawImage(ImageReader(io.BytesIO(png.tobytes())), 0, 0, width=1000, height=400)
        pdf.showPage()
        pdf.save()
        return buffer.getvalue()

    def test_scanned_pdf_pages_rendered_and_ocrd(self):
        from unittest import mock

        from django.core.files.uploadedfile import SimpleUploadedFile

        from accounts.models import User
        from evidence.services import create_evidence
        from ocr_engine.pipeline import process_evidence_item

        class StubEngine:
            name = "stub-ocr"
            version = "test"

            def run(self, image):
                assert image is not None and image.ndim == 3
                return "Invoice No: INV-SCAN-1\nGrand Total: 1457.90 USD\n"

        user = User.objects.create_user(email="ada@example.com", password="x" * 12)
        upload = SimpleUploadedFile("scan.pdf", self._scanned_pdf_bytes(), content_type="application/pdf")
        item = create_evidence(user, title="Scanned receipt", uploads=[upload])

        with mock.patch("ocr_engine.pipeline.get_engine", return_value=StubEngine()):
            extraction = process_evidence_item(item)

        item.refresh_from_db()
        self.assertEqual(item.processing_status, "NEEDS_REVIEW")
        self.assertIn("pdf-render", extraction.extraction_engine)
        self.assertEqual(extraction.extracted_data["total"], "1457.90")
        self.assertGreaterEqual(extraction.preprocessing_metadata.get("pdf_pages_rendered", 0), 1)


class WarrantyMonthsExtractionTests(SimpleTestCase):
    def test_variants(self):
        from ocr_engine.extraction import extract_warranty_months as w

        self.assertEqual(w("Includes 2 year warranty"), 24)
        self.assertEqual(w("Warranty: 12 months"), 12)
        self.assertEqual(w("1-Year Limited Warranty"), 12)
        self.assertEqual(w("Warranty period 3 yrs"), 36)
        self.assertIsNone(w("Thanks for shopping"))
        self.assertIsNone(w("Warranty: lifetime"))


class OcriaEngineTests(TestCase):
    def test_get_engine_selects_ocria(self):
        from ocr_engine.engines import OcriaEngine, get_engine

        self.assertIsInstance(get_engine("ocria-nano"), OcriaEngine)

    def test_missing_liteparse_is_engine_unavailable(self):
        import sys
        from unittest import mock

        from ocr_engine.engines import EngineUnavailable, OcriaEngine

        with mock.patch.object(OcriaEngine, "_parser", None), mock.patch.dict(sys.modules, {"liteparse": None}):
            with self.assertRaises(EngineUnavailable):
                OcriaEngine().run(np.zeros((8, 8), dtype="uint8"))


class StructuredSourceTests(SimpleTestCase):
    def test_jsonld_order_email(self):
        from ocr_engine.structured import jsonld_fields

        html = ('<script type="application/ld+json">{"@context":"http://schema.org","@type":"Order",'
                '"orderNumber":"112-777","orderDate":"2025-03-12T10:00:00Z","priceCurrency":"INR",'
                '"price":"4999.00","seller":{"@type":"Organization","name":"Acme Store"}}</script>')
        data, conf = jsonld_fields(html)
        self.assertEqual(data, {"order_number": "112-777", "retailer": "Acme Store", "currency": "INR",
                                "total": "4999.00", "purchase_date": "2025-03-12"})
        self.assertGreaterEqual(min(conf.values()), 0.9)

    def test_gst_einvoice_qr_roundtrip(self):
        import base64
        import json

        import qrcode

        from ocr_engine.structured import qr_fields

        def b64(obj):
            return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

        payload = {"data": json.dumps({"SellerGstin": "29ABCDE1234F1Z5", "DocNo": "INV-77",
                                       "DocDt": "12/03/2025", "TotVal": 1180.0})}
        token = f"{b64({'alg': 'RS256'})}.{b64(payload)}.sig"
        img = np.array(qrcode.make(token, box_size=4).convert("L"))
        data, _ = qr_fields(img)
        self.assertEqual((data["invoice_number"], data["purchase_date"], data["total"]),
                         ("INV-77", "2025-03-12", "1180.00"))

    def test_no_code_is_empty(self):
        from ocr_engine.structured import qr_fields

        self.assertEqual(qr_fields(np.full((200, 200), 255, dtype="uint8")), ({}, {}))


class TextAngleTests(SimpleTestCase):
    def _page(self, angle):
        page = np.full((700, 500), 235, dtype="uint8")
        for row in range(12):
            cv2.putText(page, f"ITEM {row} QTY 2  {row * 37 + 9}.00", (30, 60 + row * 48),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8, 20, 2)
        bg = np.full((900, 700), 60, dtype="uint8")
        bg[100:800, 100:600] = page
        m = cv2.getRotationMatrix2D((350, 450), angle, 1.0)
        return cv2.warpAffine(bg, m, (700, 900), borderValue=60)

    def test_tilt_is_found_on_dark_table(self):
        from ocr_engine.preprocess import estimate_text_angle

        for angle in (0, 8, -20, 33):
            got = estimate_text_angle(self._page(angle))
            self.assertAlmostEqual(got, -angle, delta=1.5)

    def test_deskew_keeps_page_in_frame(self):
        from ocr_engine.preprocess import deskew

        out, angle = deskew(self._page(25))
        self.assertAlmostEqual(angle, -25, delta=1.5)
        self.assertGreaterEqual(out.shape[0], 900)


class QrPayloadTests(SimpleTestCase):
    def test_gs1_digital_link(self):
        from ocr_engine.structured import parse_qr_text

        d, _ = parse_qr_text("https://id.gs1.org/01/09506000134352/21/SN%2012345?17=261231")
        self.assertEqual((d["barcode"], d["serial_number"]), ("09506000134352", "SN 12345"))

    def test_gs1_element_string(self):
        from ocr_engine.structured import parse_qr_text

        d, _ = parse_qr_text("(01)09506000134352(21)ABC123")
        self.assertEqual((d["barcode"], d["serial_number"]), ("09506000134352", "ABC123"))

    def test_upi_gives_retailer_and_total(self):
        from ocr_engine.structured import parse_qr_text

        d, c = parse_qr_text("upi://pay?pa=shop@bank&pn=Acme%20Stores&am=499.50&cu=INR")
        self.assertEqual((d["retailer"], d["total"], d["currency"]), ("Acme Stores", "499.50", "INR"))
        self.assertLess(c["total"], 0.9)  # a payment amount is a weaker hint than an invoice total

    def test_product_url_with_serial_and_imei(self):
        from ocr_engine.structured import parse_qr_text

        d, _ = parse_qr_text("https://maker.example/register?sn=XY-99&imei=490154203237518")
        self.assertEqual((d["serial_number"], d["imei"], d["qr_code"][:8]), ("XY-99", "490154203237518", "https://"))

    def test_bare_imei_needs_valid_checksum(self):
        from ocr_engine.structured import parse_qr_text

        self.assertEqual(parse_qr_text("490154203237518")[0], {"imei": "490154203237518"})
        self.assertEqual(parse_qr_text("490154203237519")[0], {})
        self.assertEqual(parse_qr_text("hello")[0], {})

    def test_product_qr_image_end_to_end(self):
        import qrcode

        from ocr_engine.structured import qr_fields

        img = np.array(qrcode.make("https://maker.example/p?serial=ZZ-1", box_size=4).convert("L"))
        data, _ = qr_fields(img)
        self.assertEqual((data["serial_number"], data["qr_code"]), ("ZZ-1", "https://maker.example/p?serial=ZZ-1"))
