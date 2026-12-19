"""Deterministic, rule-based field extraction from OCR/plain text (PRD 4.6.4).

No AI, no guessing: a field is only present when a label or a strong pattern
matches. Missing stays missing (rule 22). Confidence here is a routing hint
for the reviewer (labelled match > pattern-only match > heuristic), never
proof of correctness (PRD 4.6.5).
"""
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

CURRENCY_CODES = ["USD", "EUR", "GBP", "INR", "AED", "AUD", "CAD", "JPY", "CHF", "SGD", "NZD", "ZAR"]
CURRENCY_SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP", "₹": "INR", "¥": "JPY"}

DATE_FORMATS = [
    "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y", "%d %b %Y", "%d %B %Y",
    "%b %d, %Y", "%B %d, %Y", "%d.%m.%Y", "%Y/%m/%d", "%d-%b-%Y",
]

MONEY_RE = r"(-?[\d]{1,3}(?:,\d{3})*(?:\.\d{2})|-?[\d]+\.\d{2}|-?[\d]{1,3}(?:,\d{3})+)"


def parse_money(raw):
    if raw is None:
        return None
    cleaned = re.sub(r"[^\d.\-]", "", str(raw).replace(",", ""))
    try:
        return str(Decimal(cleaned))
    except InvalidOperation:
        return None


def parse_date(raw):
    if not raw:
        return None
    raw = raw.strip().strip(".,;")
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _labelled(text, patterns):
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return match.group(1).strip(" :#")
    return None


def _money_field(text, patterns):
    value = _labelled(text, patterns)
    return parse_money(value) if value is not None else None


_WARRANTY_RES = [
    re.compile(r"(\d{1,2})\s*[- ]?\s*(year|yr|month|mo)s?\b[^\n]{0,25}warrant", re.I),
    re.compile(r"warrant\w*[^\n\d]{0,25}(\d{1,2})\s*[- ]?\s*(year|yr|month|mo)s?\b", re.I),
]


def extract_warranty_months(text):
    """'2 year warranty' / 'Warranty: 12 months' -> months (1..120) or None."""
    for pattern in _WARRANTY_RES:
        match = pattern.search(text or "")
        if match:
            months = int(match.group(1)) * (12 if match.group(2).lower() in ("year", "yr") else 1)
            if 1 <= months <= 120:
                return months
    return None


def normalize_ocr_text(text):
    """Repair common, unambiguous OCR spacing damage before parsing: a decimal
    point split from its digits ("5499 .00" / "1295. 46"). Nothing is invented."""
    text = re.sub(r"(\d)[ \t]+([.,])(\d{2})\b", r"\1\2\3", text)
    return re.sub(r"(\d)([.,])[ \t]+(\d{2})\b", r"\1\2\3", text)


def _reconcile_total(text, data, confidence):
    """A total line whose number lost its last digit(s) ("TOTAL 8492.4") can be
    confirmed from the arithmetic on the receipt itself: it is only filled when
    subtotal/tax/discount/delivery add up to a figure that the damaged token is
    an exact prefix of. Confidence stays low so the reviewer checks it."""
    if "total" in data or "subtotal" not in data:
        return
    match = re.search(r"(?:^|\n)[ \t]*total[ \t]*[:#-]?[ \t]*(-?[\d,]+(?:\.\d?)?)[ \t]*(?:\n|$)", text, re.IGNORECASE)
    if not match:
        return
    try:
        expected = Decimal(data["subtotal"]) + Decimal(data.get("tax", "0")) - abs(Decimal(data.get("discount", "0"))) + Decimal(data.get("delivery_charge", "0"))
    except InvalidOperation:
        return
    seen = match.group(1).replace(",", "")
    candidate = f"{expected:.2f}"
    if seen and candidate.startswith(seen) and candidate != seen:
        data["total"] = candidate
        confidence["total"] = 0.5


def extract_identifiers(text):
    """Find serial/IMEI/barcode candidates in free text (Shelfie scan).

    Returns [{type, value, label_line, confidence}] de-duplicated by
    (type, value). Labelled serials score highest; bare 15-digit runs are
    IMEI candidates; bare 8/12/13/14-digit runs are barcode candidates.
    Pure/deterministic — safe to unit-test without any OCR engine.
    """
    if not text:
        return []
    found = {}

    def add(itype, value, line, confidence):
        value = value.strip().strip(".,;")
        if not value:
            return
        key = (itype, value.upper())
        if key not in found or confidence > found[key]["confidence"]:
            found[key] = {"type": itype, "value": value, "label_line": line.strip()[:120], "confidence": confidence}

    for line in text.splitlines():
        for match in re.finditer(r"(?:s/n|serial(?:\s*no\.?)?|sn)[:#]?\s*([A-Za-z0-9][A-Za-z0-9\-]{5,})", line, re.IGNORECASE):
            add("SERIAL", match.group(1), line, 0.9)
        for match in re.finditer(r"(?:imei)[:#]?\s*(\d[\d\s\-]{12,}\d)", line, re.IGNORECASE):
            digits = re.sub(r"\D", "", match.group(1))
            if len(digits) == 15:
                add("IMEI", digits, line, 0.95)
        # Bare barcodes: EAN-8/UPC-A/EAN-13/ITF-14 — whole-token digit runs.
        for match in re.finditer(r"(?<![\d])(\d{8}|\d{12}|\d{13}|\d{14})(?![\d])", line):
            digits = match.group(1)
            # Skip plausible prices/dates: EAN-13/14 check digit filter is
            # overkill here; labelled candidates already won above.
            add("BARCODE", digits, line, 0.6)
        for match in re.finditer(r"(?<![\d])(\d{15})(?![\d])", line):
            add("IMEI", match.group(1), line, 0.7)
    return sorted(found.values(), key=lambda c: -c["confidence"])


def extract_fields(text):
    """Returns (candidate_data, confidence_data). Partial extraction is normal."""
    data = {}
    confidence = {}
    if not text:
        return data, confidence
    text = normalize_ocr_text(text)

    # Currency: explicit code or symbol near a money value.
    currency = None
    code_match = re.search(r"\b(" + "|".join(CURRENCY_CODES) + r")\b", text)
    if code_match:
        currency = code_match.group(1)
    else:
        for symbol, code in CURRENCY_SYMBOLS.items():
            if symbol in text:
                currency = code
                break
    if currency:
        data["currency"] = currency
        confidence["currency"] = 0.7

    fields = {
        "invoice_number": _labelled(text, [
            r"(?:invoice|inv\.?|bill)\s*(?:no\.?|number|#)?\s*[:#-]?\s*([A-Za-z0-9\-/]+)",
        ]),
        "order_number": _labelled(text, [
            r"(?:order|ord\.?)\s*(?:no\.?|number|#)?\s*[:#-]?\s*([A-Za-z0-9\-/]+)",
        ]),
        "purchase_date": None,
    }
    for key in ("invoice_number", "order_number"):
        if fields[key]:
            data[key] = fields[key].strip(".,;")
            confidence[key] = 0.9

    raw_date = _labelled(text, [
        r"(?:date|dated|invoice date|order date)\s*[:#-]?\s*([0-9A-Za-z ,./\-]+)",
    ])
    parsed_date = parse_date(raw_date) if raw_date else None
    if parsed_date is None:
        # A lone ISO-looking date anywhere is still a candidate (pattern-only).
        iso = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text)
        parsed_date = iso.group(1) if iso else None
        if parsed_date:
            confidence["purchase_date"] = 0.6
    if parsed_date:
        data["purchase_date"] = parsed_date
        confidence.setdefault("purchase_date", 0.9)

    money_fields = {
        "total": [
            r"(?:grand\s*total|total\s*due|amount\s*due|balance\s*due)\s*[:#-]?[<>\s]*" + MONEY_RE,
            r"(?:^|\n)\s*total\s*[:#-]?\s*" + MONEY_RE,
        ],
        "subtotal": [r"(?:sub\s*-?\s*total|subtotal)\s*[:#-]?\s*" + MONEY_RE],
        "tax": [r"(?:tax|vat|gst|sales\s*tax)\s*(?:\(?\d{1,2}(?:\.\d+)?\s*%\)?)?\s*[:#-]?\s*" + MONEY_RE],
        "discount": [r"discount\s*[:#-]?\s*(?:-?\s*)" + MONEY_RE],
        "delivery_charge": [r"(?:delivery|shipping|freight)\s*(?:charge|fee)?\s*[:#-]?\s*" + MONEY_RE],
    }
    for key, patterns in money_fields.items():
        value = _money_field(text, patterns)
        if value is not None:
            data[key] = value
            confidence[key] = 0.9

    _reconcile_total(text, data, confidence)

    serial = _labelled(text, [
        r"(?:s/n|serial(?:\s*no\.?)?|imei)\s*[:#-]?\s*([A-Za-z0-9\*\-]{6,})",
    ])
    if serial:
        data["serial_number"] = serial.strip(".,;")
        confidence["serial_number"] = 0.8

    months = extract_warranty_months(text)
    if months:
        data["warranty_months"] = months
        confidence["warranty_months"] = 0.7

    # Retailer heuristic: first meaningful line, low confidence, easily corrected.
    for line in text.splitlines():
        line = line.strip()
        if line and len(line) >= 3 and not re.fullmatch(r"[\d\s./\-:]+", line):
            if len(line) <= 80:
                data["retailer"] = line
                confidence["retailer"] = 0.4
            break

    # Line items: trailing-price rows such as "USB Cable x2  499.00".
    items = []
    price_row = re.compile(r"^(.{3,80}?)\s+(?:x\s*(\d+)\s+)?" + MONEY_RE + r"\s*$", re.IGNORECASE)
    totals_words = ("total", "subtotal", "tax", "vat", "gst", "discount", "delivery", "shipping", "balance", "amount due", "invoice", "date", "s/n", "serial")
    for line in text.splitlines():
        match = price_row.match(line.strip())
        if not match:
            continue
        description = match.group(1).strip(" -:")
        if description.lower().startswith(totals_words):
            continue
        items.append({
            "description": description,
            "quantity": int(match.group(2) or 1),
            "unit_price": parse_money(match.group(3)),
        })
    if items:
        data["line_items"] = items
        confidence["line_items"] = 0.5

    return data, confidence
