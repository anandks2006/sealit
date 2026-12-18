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


_GS1_AI = {"01": "barcode", "21": "serial_number"}


def parse_qr_text(text):
    """Fields from non-invoice QR payloads: GS1 Digital Link / element strings,
    UPI payment QRs, URLs carrying a serial/IMEI, bare IMEI. Else ({}, {})."""
    from urllib.parse import parse_qs, unquote, urlparse

    data, conf = {}, {}
    text = (text or "").strip()
    if not text:
        return data, conf

    def put(key, value, c=0.9):
        value = str(value).strip()
        if value and key not in data:
            data[key], conf[key] = value, c

    if text.lower().startswith("upi://"):
        q = {k: v[0] for k, v in parse_qs(urlparse(text).query).items()}
        put("retailer", unquote(q.get("pn", "")), 0.8)
        if re.fullmatch(r"\d+(\.\d{1,2})?", q.get("am", "")):
            put("total", f"{float(q['am']):.2f}", 0.8)
            put("currency", q.get("cu", "INR"), 0.8)
        return data, conf
    if re.fullmatch(r"\d{15}", text) and sum(int(c) * (2 if i % 2 else 1) // 10 + int(c) * (2 if i % 2 else 1) % 10 for i, c in enumerate(text)) % 10 == 0:
        put("imei", text)
        return data, conf
    elements = re.findall(r"\((\d{2})\)([^()]+)", text)  # (01)0123...(21)SERIAL
    if not elements and text.lower().startswith(("http://", "https://")):
        path = urlparse(text).path.split("/")  # GS1 Digital Link: /01/<gtin>/21/<serial>
        elements = [(a, unquote(b)) for a, b in zip(path, path[1:]) if a in _GS1_AI]
    for ai, value in elements:
        if ai in _GS1_AI:
            put(_GS1_AI[ai], value, 0.95)
    if text.lower().startswith(("http://", "https://")):
        query = {k.lower(): v[0] for k, v in parse_qs(urlparse(text).query).items()}
        for key in ("sn", "serial", "serialnumber", "serial_number", "s/n"):
            put("serial_number", query.get(key, ""), 0.9)
        put("imei", query.get("imei", ""), 0.9)
        put("qr_code", text[:255], 0.95)
    return data, conf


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
            extra, extra_conf = parse_qr_text(text)
            for key, value in extra.items():
                data.setdefault(key, value)
                conf.setdefault(key, extra_conf[key])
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
