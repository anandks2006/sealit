"""Turn a product manual into candidate maintenance tasks.

Deterministic rules over the manual's text (same philosophy as the OCR
field extraction): sentences that pair an action ("replace the filter")
with a repeat interval ("every 6 months", "quarterly") become candidates.
Nothing is scheduled until a human reviews the candidates in the UI.
"""
import re

UNIT_DAYS = {"day": 1, "days": 1, "week": 7, "weeks": 7, "month": 30, "months": 30,
             "year": 365, "years": 365}
WORD_INTERVALS = {"daily": 1, "weekly": 7, "monthly": 30, "quarterly": 90,
                  "annually": 365, "yearly": 365, "annual": 365}
ACTION_RE = re.compile(
    r"\b(replace|clean|change|descale|lubricate|inspect|check|wash|empty|service|"
    r"flush|rinse|refill|tighten|calibrate|update|clear|top\s*up|recharge)\w*", re.I)
CONSUMABLE_RE = re.compile(
    r"\b(filters?|cartridges?|batter\w*|belts?|blades?|bulbs?|lamps?|bags?|brushes|"
    r"detergents?|ink|toner|nozzles?|elements?|membranes?|gaskets?|seals?|pads?)\b", re.I)

NUMERIC_INTERVAL_RE = re.compile(
    r"\b(?:every|each|once\s+every)\s+(?:(\d{1,3})\s+)?(days?|weeks?|months?|years?)\b", re.I)
WORD_INTERVAL_RE = re.compile(
    r"\b(daily|weekly|monthly|quarterly|annually|yearly|annual)\b", re.I)
# "<verb> the <object>" — used to build a readable task title.
VERB_OBJECT_RE = re.compile(
    r"\b(replace|clean|change|descale|lubricate|inspect|check|wash|empty|service|"
    r"flush|rinse|refill|tighten|calibrate|clear)\s+(?:the\s+|a\s+|all\s+)?"
    r"([A-Za-z][\w\- ]{2,40}?)(?:\s+(?:every|each|when|after|at|on|if|once|before|daily|weekly|monthly|quarterly|annually|yearly|annual)\b|[,.;]|$)", re.I)

LEAD_STRIP_RE = re.compile(
    r"^(?:note[:\-]?\s*)?(?:it is recommended to|the manufacturer recommends(?: to)?|"
    r"please\s+)?", re.I)

MAX_CANDIDATES = 30


def _segments(text):
    flat = re.sub(r"\s+", " ", text or "")
    parts = re.split(r"(?<=[.!?;])\s+|\n\s*\n", flat)
    return [p.strip() for p in parts if len(p.strip()) >= 15]


def _clean_title(raw, interval_days):
    title = LEAD_STRIP_RE.sub("", raw).strip(" -–—•·")
    title = re.sub(r"\s+", " ", title)
    title = title.rstrip(".,;:")
    if len(title) > 120:
        title = title[:120].rsplit(" ", 1)[0]
    if title:
        title = title[0].upper() + title[1:]
    return title[:200]


def _title_for(segment, match, interval_days, unit_label):
    verb_match = VERB_OBJECT_RE.search(segment)
    if verb_match:
        title = f"{verb_match.group(1).capitalize()} {verb_match.group(2).strip()} every {interval_days} days"
        return _clean_title(title, interval_days)
    start = max(0, match.start() - 70)
    window = segment[start:match.end()]
    window = re.sub(r"^[^A-Za-z]+", "", window)
    # Prefer starting at the action verb inside the window when there is one.
    verb = ACTION_RE.search(window)
    if verb:
        window = window[verb.start():]
    if len(window.strip()) < 8:
        window = f"Service every {interval_days} days"
    return _clean_title(window, interval_days)


def extract_candidates(text):
    """Deterministic maintenance-task candidates from manual text."""
    candidates = []
    seen = set()
    for segment in _segments(text):
        has_action = bool(ACTION_RE.search(segment) or CONSUMABLE_RE.search(segment))
        if not has_action:
            continue
        found = []
        for m in NUMERIC_INTERVAL_RE.finditer(segment):
            n = int(m.group(1)) if m.group(1) else 1
            days = n * UNIT_DAYS[m.group(2).lower()]
            if 1 <= days <= 3650:
                found.append((m, days, m.group(2).lower()))
        if not found:
            for m in WORD_INTERVAL_RE.finditer(segment):
                days = WORD_INTERVALS[m.group(1).lower()]
                if 1 <= days <= 3650:
                    found.append((m, days, m.group(1).lower()))
        for match, days, unit in found[:1]:  # one interval per sentence keeps titles sane
            title = _title_for(segment, match, days, unit)
            key = (re.sub(r"[^a-z0-9 ]", "", title.lower()).strip(), days)
            if key in seen or not title:
                continue
            seen.add(key)
            candidates.append({
                "title": title,
                "interval_days": days,
                "kind": "consumable" if CONSUMABLE_RE.search(segment) else "maintenance",
                "snippet": segment[:240],
            })
            if len(candidates) >= MAX_CANDIDATES:
                return sorted(candidates, key=lambda c: c["interval_days"])
    return sorted(candidates, key=lambda c: c["interval_days"])


def extract_manual_text(upload, filename):
    """Text from an uploaded manual (.txt/.md directly, .pdf via the local
    text layer, falling back to rendering + OCR for scanned PDFs)."""
    name = (filename or "").lower()
    raw = upload.read() if hasattr(upload, "read") else bytes(upload)
    if name.endswith((".txt", ".md")):
        return raw.decode("utf-8-sig", errors="replace")
    if not name.endswith(".pdf"):
        raise ValueError("Upload the manual as a PDF or text file.")
    import os
    import tempfile

    from ocr_engine.pipeline import _extract_pdf_text, _render_pdf_pages

    fd, path = tempfile.mkstemp(suffix=".pdf")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
        text = _extract_pdf_text(path)
        if len(text.strip()) >= 500:
            return text
        # Scanned PDF: render a bounded number of pages and OCR them locally.
        images = _render_pdf_pages(path, max_pages=15)
        if not images:
            raise ValueError("This PDF has no readable text layer and OCR rendering is unavailable. "
                             "Try a text (.txt) version of the manual.")
        from ocr_engine.engines import get_engine

        engine = get_engine()
        chunks = [engine.run(image) for image in images]
        return text + "\n" + "\n".join(chunks)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Couldn't read that PDF: {exc}") from exc
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
