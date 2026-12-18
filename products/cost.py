"""Cost of ownership: price paid + paid repairs, per product, in one currency.

Amounts in another currency than the purchase are left out and flagged rather
than converted (no exchange-rate source)."""
from datetime import date
from decimal import Decimal


def ownership_cost(product, today=None):
    today = today or date.today()
    item = product.purchase_items.select_related("purchase").first()
    price = currency = start = None
    if item is not None:
        currency = item.purchase.currency
        start = item.purchase.purchase_date
        if item.line_total is not None:
            price = item.line_total
        elif item.unit_price is not None:
            price = item.unit_price * item.quantity
        elif item.purchase.total is not None and item.purchase.items.count() == 1:
            price = item.purchase.total  # single-item purchase: the total is the price
    start = start or product.acquisition_date
    currency = currency or "USD"
    repairs, skipped = Decimal("0"), 0
    for record in product.service_records.exclude(cost=None):
        if record.currency == currency:
            repairs += record.cost
        else:
            skipped += 1
    out = {"currency": currency, "price": price, "service_costs": repairs, "other_currency_entries": skipped,
           "total": None, "years": None, "per_year": None, "repair_share": None, "advice": ""}
    if price is None and repairs == 0:
        return out
    total = (price or Decimal("0")) + repairs
    out["total"] = total
    if start and start <= today:
        years = max(Decimal((today - start).days) / Decimal("365.25"), Decimal("0.25"))
        out["years"] = years.quantize(Decimal("0.1"))
        out["per_year"] = (total / years).quantize(Decimal("0.01"))
    if price and price > 0:
        out["repair_share"] = int((repairs / price * 100).quantize(Decimal("1")))
        if out["repair_share"] >= 50:
            out["advice"] = f"Repairs have cost {out['repair_share']}% of the purchase price. Another repair may not be worth it."
    return out
