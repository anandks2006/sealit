"""Printable QR label sheets: stick a label on the box/device, scan it to
open the digital passport. A4 grid (3 cols x 8 rows) of ~62x36mm labels.
"""
import io

COLS = 3
ROWS = 8


def _qr_image(url, size_px=260):
    import qrcode
    from reportlab.platypus import Image as RLImage

    qr = qrcode.make(url)
    buf = io.BytesIO()
    qr.save(buf, format="PNG")
    buf.seek(0)
    return RLImage(buf, width=62, height=62)


def generate_labels_pdf(products_with_urls):
    """products_with_urls: iterable of (product, passport_url)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

    styles = getSampleStyleSheet()
    normal = styles["Normal"]
    small = styles["Code"] if "Code" in styles else normal
    buffer = io.BytesIO()
    width, height = A4
    doc = SimpleDocTemplate(
        buffer, pagesize=A4, title="Sealit product labels",
        leftMargin=10 * mm, rightMargin=10 * mm, topMargin=10 * mm, bottomMargin=10 * mm,
    )
    cell_w = (width - 20 * mm) / COLS
    cell_h = (height - 20 * mm) / ROWS

    def cell(product, url):
        serials = ", ".join(i.identifier_value for i in product.identifiers.all()[:2])
        inner = Table([[
            _qr_image(url),
            [Paragraph(f"<b>{product.brand} {product.name}</b>".strip(), normal),
             Paragraph(serials or product.location or "", small)],
        ]], colWidths=[66, cell_w - 72])
        inner.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                   ("LEFTPADDING", (0, 0), (-1, -1), 2),
                                   ("RIGHTPADDING", (0, 0), (-1, -1), 2)]))
        return inner

    items = list(products_with_urls)
    # Pad the final sheet so the table grid is complete (blank cells).
    story = []
    for start in range(0, len(items), COLS * ROWS):
        sheet = items[start:start + COLS * ROWS]
        rows = []
        for r in range(ROWS):
            row = []
            for c in range(COLS):
                idx = r * COLS + c
                if idx < len(sheet):
                    product, url = sheet[idx]
                    row.append(cell(product, url))
                else:
                    row.append("")
            rows.append(row)
        table = Table(rows, colWidths=[cell_w] * COLS, rowHeights=[cell_h] * ROWS)
        table.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.7, "#888888"),
            ("INNERGRID", (0, 0), (-1, -1), 0.4, "#bbbbbb"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(table)
        if start + COLS * ROWS < len(items):
            from reportlab.platypus import PageBreak

            story.append(PageBreak())
    if not items:
        story.append(Paragraph("No products to label.", normal))
    doc.build(story)
    buffer.seek(0)
    return buffer
