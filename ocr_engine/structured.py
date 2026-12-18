"""Structured sources that need no OCR: schema.org JSON-LD in order emails and
QR/barcodes on invoices. Returns (data, confidence) in extract_fields' shape.
Everything here is still a *candidate* for human review, never auto-accepted."""
import base64
import json
import re
from datetime import datetime
from html.parser import HTMLParser


def _as_list(value):
    return value if isinstance(value, list) else [] if value is None else [value]


def _walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def _name(value):
    if isinstance(value, dict):
        return str(value.get("name") or "").strip()
    return str(value or "").strip()


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self._skip = [], 0

    def handle_starttag(self, tag, attrs):
        self._skip += tag in ("script", "style")

    def handle_endtag(self, tag):
        self._skip -= tag in ("script", "style")
        self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(html):
    parser = _Text()
    parser.feed(html or "")
    return re.sub(r"\n\s*\n+", "\n", "".join(parser.parts)).strip()


def jsonld_fields(html):
    """Fields from a schema.org Order/Invoice in an email's HTML, else ({}, {})."""
    data, conf = {}, {}
    scripts = re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html or "", re.S | re.I)
    for script in scripts:
        try:
            doc = json.loads(script)
        except ValueError:
            continue
        for node in _walk(doc):
            types = {str(t) for t in _as_list(node.get("@type"))}
            if not types & {"Order", "Invoice", "ParcelDelivery"}:
                continue
            order = node.get("partOfOrder") if isinstance(node.get("partOfOrder"), dict) else node
            offer = order.get("totalPaymentDue") or node.get("totalPaymentDue")
            offer = offer if isinstance(offer, dict) else {}
            pairs = {
                "order_number": order.get("orderNumber") or node.get("orderNumber"),
                "retailer": _name(order.get("seller") or order.get("merchant") or node.get("provider")),
                "currency": order.get("priceCurrency") or offer.get("priceCurrency"),
                "total": order.get("price") or offer.get("price"),
                "purchase_date": str(order.get("orderDate") or "")[:10],
            }
            for key, value in pairs.items():
                if value not in (None, "") and key not in data:
                    data[key] = str(value).strip()
                    conf[key] = 0.95
    return data, conf


def _gst_payload(text):
    """India GST e-invoice QR: a JWT whose payload carries `data` (JSON string)."""
    parts = text.strip().split(".")
    if len(parts) != 3:
        return None
    try:
        body = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
        inner = body.get("data")
        return json.loads(inner) if isinstance(inner, str) else inner
    except (ValueError, TypeError):
        return None


def qr_fields(image):
    """Decode QR/barcodes on a BGR/gray image. The GST e-invoice signature is NOT verified."""
    import cv2

    data, conf = {}, {}
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    texts = ()
    # Aruco-based detector finds far more QRs than the default one; retry 2x for small codes.
    for scale in (1, 2):
        try:
            img = gray if scale == 1 else cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
            ok, found, _pts, _ = cv2.QRCodeDetectorAruco().detectAndDecodeMulti(img)
        except cv2.error:
            continue
        texts = [t for t in (found if ok else ()) if t]
        if texts:
            break
    for text in texts:
        doc = _gst_payload(text) if text else None
        if not isinstance(doc, dict):
            continue
        if doc.get("DocNo"):
            data["invoice_number"], conf["invoice_number"] = str(doc["DocNo"]), 0.95
        if doc.get("DocDt"):
            try:
                data["purchase_date"] = datetime.strptime(doc["DocDt"], "%d/%m/%Y").date().isoformat()
                conf["purchase_date"] = 0.95
            except ValueError:
                pass
        if doc.get("TotVal") is not None:
            data["total"], conf["total"] = f"{float(doc['TotVal']):.2f}", 0.95
            data["currency"], conf["currency"] = "INR", 0.9
        if doc.get("SellerGstin"):
            data["seller_gstin"], conf["seller_gstin"] = str(doc["SellerGstin"]), 0.95
    try:
        found = cv2.barcode.BarcodeDetector().detectAndDecode(gray)[1]
    except (cv2.error, AttributeError):
        found = ()
    codes = [c for c in (found if isinstance(found, (list, tuple)) else [found]) if c]
    if codes:
        data["barcode"], conf["barcode"] = codes[0], 0.95
    return data, conf
