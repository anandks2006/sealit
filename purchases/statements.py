"""Bank/card statement import + deterministic purchase matching.

No ML: a statement line earns a suggestion from three explainable signals —
amount closeness, date proximity, and merchant-token overlap with existing
purchases. The human always confirms (link / create / dismiss); nothing is
auto-booked, mirroring the OCR review-first rule.
"""
import csv
import io
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from django.db.models import Q

from .models import Purchase, StatementImport, StatementLine, StatementLineStatus

DATE_FORMATS = (
    "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%d-%b-%Y", "%d %b %Y",
    "%d-%b-%y", "%m/%d/%Y", "%d.%m.%Y", "%Y%m%d",
)

ALIASES = {
    "date": {"date", "valuedate", "txndate", "transactiondate", "postingdate", "txnposteddate"},
    "description": {"description", "narration", "particulars", "details", "merchant",
                    "remark", "remarks", "transactiondetails", "notes", "name"},
    "debit": {"debit", "withdrawal", "withdrawals", "debitamount", "dr", "dramount", "moneyout"},
    "credit": {"credit", "deposit", "deposits", "creditamount", "cr", "cramount", "moneyin"},
    "amount": {"amount", "value", "txnamount", "transactionamount"},
    "balance": {"balance", "runningbalance", "bal", "closingbalance"},
    "drcr": {"drcr", "type", "indicator", "txntype"},
}

STOPWORDS = {
    "the", "and", "pvt", "ltd", "limited", "inc", "llc", "com", "co", "private",
    "india", "stores", "store", "shop", "www", "http", "https",
}

MATCH_WINDOW_DAYS = 45
SUGGEST_THRESHOLD = 45   # store a suggestion
STRONG_THRESHOLD = 60    # status SUGGESTED (UI highlights it)


def _norm_header(value):
    return re.sub(r"[^a-z0-9]", "", (value or "").lower())


def _parse_date(raw):
    text = str(raw or "").strip()
    if not text:
        return None
    text = text.split("T")[0].split(" ")[0].strip()
    text = text.rstrip(",")
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _parse_amount(raw):
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1]
    text = re.sub(r"(?i)\b(dr|cr)\b\.?$", "", text).strip()
    text = re.sub(r"[₹$€£,\s]", "", text)
    if text.startswith("-"):
        negative = True
        text = text[1:]
    elif text.startswith("+"):
        text = text[1:]
    if not text:
        return None
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return -value if negative else value


def parse_statement_text(text):
    """Parse CSV/TSV text into (rows, errors). Each row is a dict with
    line_date, description, signed amount (negative = out), balance."""
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not reader.fieldnames:
        raise ValueError("That file has no header row — export the statement as CSV.")
    columns = {}
    for field in reader.fieldnames:
        key = _norm_header(field)
        for role, aliases in ALIASES.items():
            if key in aliases and role not in columns:
                columns[role] = field
    if "date" not in columns or "description" not in columns:
        raise ValueError("Couldn't find date/description columns. Expected headers like "
                         "Date, Description, Debit, Credit (or Amount, Balance).")
    if "amount" not in columns and "debit" not in columns and "credit" not in columns:
        raise ValueError("Couldn't find amount/debit/credit columns in that file.")

    rows, errors = [], []
    prev_balance = None
    for lineno, raw_row in enumerate(reader, start=2):
        row = {(k or ""): v for k, v in raw_row.items()}

        def cell(role):
            field = columns.get(role)
            return row.get(field) if field else None

        line_date = _parse_date(cell("date"))
        if line_date is None:
            errors.append({"row": lineno, "reason": "unrecognised date"})
            continue
        description = str(cell("description") or "").strip()[:500]
        if not description:
            errors.append({"row": lineno, "reason": "missing description"})
            continue
        balance = _parse_amount(cell("balance")) if "balance" in columns else None

        if "debit" in columns or "credit" in columns:
            debit = abs(_parse_amount(cell("debit")) or Decimal("0"))
            credit = abs(_parse_amount(cell("credit")) or Decimal("0"))
            if debit == 0 and credit == 0:
                errors.append({"row": lineno, "reason": "no amount"})
                continue
            amount = credit - debit
        elif "drcr" in columns and "amount" in columns:
            magnitude = _parse_amount(cell("amount"))
            if magnitude is None or magnitude == 0:
                errors.append({"row": lineno, "reason": "no amount"})
                continue
            flag = str(cell("drcr") or "").strip().lower()
            amount = abs(magnitude) if flag.startswith("cr") or "credit" in flag else -abs(magnitude)
        else:
            amount = _parse_amount(cell("amount"))
            if amount is None or amount == 0:
                errors.append({"row": lineno, "reason": "no amount"})
                continue
            # Exports with a running balance sometimes print outflows as
            # positive numbers; the balance delta disambiguates exactly.
            if balance is not None and prev_balance is not None:
                delta = balance - prev_balance
                if delta and abs(abs(delta) - abs(amount)) <= Decimal("0.01"):
                    amount = abs(amount) if delta > 0 else -abs(amount)
        if balance is not None:
            prev_balance = balance
        rows.append({"line_date": line_date, "description": description,
                     "amount": amount, "balance": balance})
    return rows, errors


def _tokens(text):
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {w for w in words if len(w) >= 3 and w not in STOPWORDS}


def merchant_score(description, retailer_name):
    desc_tokens, ret_tokens = _tokens(description), _tokens(retailer_name)
    if not desc_tokens or not ret_tokens:
        return 0
    if ret_tokens <= desc_tokens or desc_tokens <= ret_tokens:
        return 25
    squashed_desc = re.sub(r"[^a-z0-9]", "", description.lower())
    squashed_ret = re.sub(r"[^a-z0-9]", "", (retailer_name or "").lower())
    if squashed_ret and squashed_ret in squashed_desc:
        return 25
    union = desc_tokens | ret_tokens
    if not union:
        return 0
    return round(25 * len(desc_tokens & ret_tokens) / len(union))


def score_purchase(line_date, amount, description, purchase):
    """0–100 deterministic match score for one candidate purchase."""
    amount = abs(amount)
    if amount == 0 or purchase.total is None:
        return 0
    diff = abs(abs(purchase.total) - amount)
    rel = float(diff / amount) if amount else 1.0
    if diff == 0:
        amount_score = 50
    elif rel <= 0.01:
        amount_score = 40
    elif rel <= 0.05:
        amount_score = 28
    elif rel <= 0.10:
        amount_score = 15
    else:
        amount_score = 0
    if purchase.purchase_date is None:
        date_score = 0
    else:
        days = abs((purchase.purchase_date - line_date).days)
        date_score = (25 if days == 0 else 22 if days <= 2 else 18 if days <= 5
                      else 14 if days <= 10 else 9 if days <= 21 else 5 if days <= MATCH_WINDOW_DAYS else 0)
    return amount_score + date_score + merchant_score(description, purchase.retailer_name)


def best_suggestion(owner, line_date, amount, description):
    """(purchase, score) of the best existing purchase for an outflow line."""
    from datetime import timedelta

    candidates = Purchase.objects.filter(
        owner=owner, total__isnull=False, purchase_date__isnull=False,
    ).filter(Q(purchase_date__gte=line_date - timedelta(days=MATCH_WINDOW_DAYS))
             & Q(purchase_date__lte=line_date + timedelta(days=MATCH_WINDOW_DAYS)))
    best, best_score = None, 0
    for purchase in candidates:
        score = score_purchase(line_date, amount, description, purchase)
        if score > best_score:
            best, best_score = purchase, score
    return best, best_score


def clean_retailer(description):
    """Best-effort merchant name from a statement narration: drop leading
    reference codes and trailing junk, title-case the rest."""
    text = re.sub(r"^\s*[A-Z0-9]{6,}\s*[-/ ]\s*", "", description or "")
    text = re.sub(r"\s{2,}", " ", text).strip(" -/").strip()
    return (text.title()[:200] if text else "Purchase")


def run_import(owner, source_name, text):
    """Parse + persist an import. Returns (statement, counts dict)."""
    rows, errors = parse_statement_text(text)
    statement = StatementImport.objects.create(owner=owner, source_name=(source_name or "")[:255])
    counts = {"lines": 0, "suggested": 0, "duplicates": 0, "inflow": 0, "skipped": len(errors)}
    for row in rows:
        counts["lines"] += 1
        is_duplicate = StatementLine.objects.filter(
            statement__owner=owner, line_date=row["line_date"], amount=row["amount"],
            description__iexact=row["description"],
        ).exclude(statement=statement).exists()
        if is_duplicate:
            status = StatementLineStatus.DUPLICATE
            counts["duplicates"] += 1
            suggestion, score = None, 0
        elif row["amount"] > 0:
            status = StatementLineStatus.INFLOW
            counts["inflow"] += 1
            suggestion, score = None, 0
        else:
            suggestion, score = best_suggestion(owner, row["line_date"], row["amount"], row["description"])
            if suggestion is not None and score < SUGGEST_THRESHOLD:
                suggestion = None
            status = (StatementLineStatus.SUGGESTED if suggestion is not None and score >= STRONG_THRESHOLD
                      else StatementLineStatus.PENDING)
            if status == StatementLineStatus.SUGGESTED:
                counts["suggested"] += 1
        StatementLine.objects.create(
            statement=statement, line_date=row["line_date"], description=row["description"],
            amount=row["amount"], balance=row["balance"], status=status,
            suggested_purchase=suggestion,
            match_score=score,
        )
    return statement, counts
