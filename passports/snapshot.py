"""Insurance inventory snapshot: insurer-ready PDF/CSV of everything the
user owns, valued at documented purchase price (no invented valuations).

Value basis per product (first match wins):
  1. Linked purchase item line total (or unit_price × quantity)
  2. "Not documented" — counted in the item list, excluded from totals
"""
import csv
import io
from html import escape as _esc
from decimal import Decimal

from django.utils import timezone


def inventory_rows(user):
    products = (
        user.products.exclude(current_status="ARCHIVED")
        .select_related("category")
        .prefetch_related("identifiers", "purchase_items__purchase")
        .order_by("name")
    )
    rows = []
    for product in products:
        value = None
        basis = "Not documented"
        purchase_date = product.acquisition_date
        retailer = ""
        item = product.purchase_items.first()
        if item is not None:
            purchase = item.purchase
            retailer = purchase.retailer_name or ""
            purchase_date = purchase.purchase_date or purchase_date
            if item.line_total is not None:
                value = item.line_total
            elif item.unit_price is not None:
                value = (item.unit_price * item.quantity).quantize(Decimal("0.01"))
            if value is not None:
                basis = f"Purchase invoice {purchase.invoice_number}".strip() if purchase.invoice_number else "Purchase record"
                if purchase.total is not None and not purchase.invoice_number:
                    basis = "Purchase record"
        rows.append({
            "product": product,
            "name": f"{product.brand} {product.name} {product.model}".strip(),
            "category": product.category.name if product.category_id else "Uncategorised",
            "identifiers": ", ".join(i.identifier_value for i in product.identifiers.all()) or "—",
            "purchase_date": purchase_date,
            "retailer": retailer,
            "value": value,
            "basis": basis,
            "currency": item.purchase.currency if item is not None else user.preferred_currency,
        })
    return rows


def documented_total(rows):
    return sum((r["value"] for r in rows if r["value"] is not None), Decimal("0"))


def inventory_csv(user):
    rows = inventory_rows(user)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Item", "Category", "Serial / IMEI / barcode", "Purchase date", "Retailer",
                     "Value (purchase price)", "Currency", "Value basis"])
    for r in rows:
        writer.writerow([r["name"], r["category"], r["identifiers"], r["purchase_date"] or "",
                         r["retailer"], str(r["value"]) if r["value"] is not None else "", r["currency"], r["basis"]])
    writer.writerow([])
    writer.writerow([f"Documented total ({len(rows)} items, {sum(1 for r in rows if r['value'] is not None)} with documented value)",
                     documented_total(rows)])
    return buffer.getvalue()


def _thumb(path, max_w=72, max_h=54):
    try:
        from PIL import Image as PILImage
        from reportlab.platypus import Image as RLImage

        with PILImage.open(path) as im:
            im.thumbnail((max_w * 2, max_h * 2))
            buf = io.BytesIO()
            im.convert("RGB").save(buf, format="JPEG", quality=75)
            buf.seek(0)
            return RLImage(buf, width=min(max_w, im.width), height=min(max_h, im.height))
    except Exception:
        return ""


def generate_insurance_pdf(user):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    rows = inventory_rows(user)
    total = documented_total(rows)
    styles = getSampleStyleSheet()
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, title="Sealit insurance inventory snapshot")
    story = [
        Paragraph("Insurance Inventory Snapshot", styles["Title"]),
        Paragraph(f"Generated {timezone.localdate().isoformat()} for {_esc(user.display_name or user.email)} ({_esc(user.email)}), "
                  f"{len(rows)} item(s), {sum(1 for r in rows if r['value'] is not None)} with documented purchase value. "
                  f"Documented total: {total}.", styles["Normal"]),
        Spacer(1, 8),
        Paragraph("Values are documented purchase prices from linked invoices, not current replacement estimates.", styles["Normal"]),
        Spacer(1, 12),
    ]
    header = [Paragraph(f"<b>{h}</b>", styles["Normal"]) for h in
              ("Photo", "Item", "Category", "Serial / IMEI", "Purchased", "Value (purchase)")]
    data = [header]
    for r in rows:
        product = r["product"]
        thumb = _thumb(product.image.path) if product.image else ""
        purchased = " ".join(x for x in [str(r["purchase_date"] or ""), r["retailer"]] if x) or "—"
        value = f"{r['currency']} {r['value']}" if r["value"] is not None else "Not documented"
        data.append([
            thumb,
            Paragraph(f"<b>{_esc(r['name'])}</b>", styles["Normal"]),
            Paragraph(_esc(r["category"]), styles["Normal"]),
            Paragraph(_esc(r["identifiers"]), styles["Normal"]),
            Paragraph(_esc(purchased), styles["Normal"]),
            Paragraph(_esc(value), styles["Normal"]),
        ])
    table = Table(data, colWidths=[78, 150, 90, 110, 110, 110], repeatRows=1)
    table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, "#999999"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("BACKGROUND", (0, 0), (-1, 0), "#e8ece7"),
    ]))
    story.append(table)
    story.append(Spacer(1, 10))
    story.append(Paragraph(
        "Generated by Sealit from the owner's records. Purchase values are as documented on linked "
        "invoices; items marked “Not documented” have no linked purchase price.", styles["Normal"]))
    doc.build(story)
    buffer.seek(0)
    return buffer
