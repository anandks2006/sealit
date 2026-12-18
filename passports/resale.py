"""Resale pack: a ready-to-paste listing text for a product. Financial details
(price paid, invoice numbers) are never included; the buyer gets the product
facts and a link to the shared passport (see sections in api.resale_pack)."""
from datetime import date

from .services import build_passport_context


def _age(since, today):
    if not since:
        return ""
    months = (today.year - since.year) * 12 + today.month - since.month - (today.day < since.day)
    years, rest = divmod(max(months, 0), 12)
    parts = [f"{years} year{'s' * (years != 1)}"] if years else []
    if rest or not years:
        parts.append(f"{rest} month{'s' * (rest != 1)}")
    return " ".join(parts)


def listing_text(product, link_url, today=None):
    today = today or date.today()
    ctx = build_passport_context(product)
    title = " ".join(x for x in (product.brand, product.name, product.model) if x)
    lines = [f"{title} — for sale"]
    if product.acquisition_date:
        lines.append(f"Owned for {_age(product.acquisition_date, today)} (since {product.acquisition_date:%b %Y}).")
    live = [w for w in ctx["warranties"] if w.effective_status in ("ACTIVE", "EXPIRING_SOON") and w.end_date]
    if live:
        w = max(live, key=lambda w: w.end_date)
        lines.append(f"Still under warranty until {w.end_date:%d %b %Y} ({w.provider or w.get_coverage_type_display()}).")
    elif ctx["warranties"]:
        lines.append("Original warranty has ended.")
    if ctx["services"]:
        lines.append(f"Service history on record: {len(ctx['services'])} entr{'y' if len(ctx['services']) == 1 else 'ies'}.")
    else:
        lines.append("No repairs on record.")
    if ctx["purchases"]:
        lines.append("Original purchase invoice available on request.")
    lines += ["", f"Product passport (warranty, service and ownership history): {link_url}"]
    return "\n".join(lines)
