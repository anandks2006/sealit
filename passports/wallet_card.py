"""Wallet card PDF: a credit-card-sized (85x54mm) carry summary for one
product — QR to its passport plus the facts you'd want in your wallet
(name, serial, warranty end, location).
"""
import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet

CARD_W_MM = 85
CARD_H_MM = 54


def generate_wallet_card_pdf(product, passport_url):
    import qrcode
    from reportlab.lib.units import mm
    from reportlab.platypus import Image as RLImage
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

    styles = getSampleStyleSheet()
    white = ParagraphStyle("wc-white", parent=styles["Normal"], textColor=colors.white, fontSize=9, leading=11)
    white_small = ParagraphStyle("wc-small", parent=white, fontSize=7, leading=9, textColor=colors.HexColor("#b9c4be"))
    white_brand = ParagraphStyle("wc-brand", parent=white, fontSize=7, leading=9, textColor=colors.HexColor("#e8b64c"))

    qr_buf = io.BytesIO()
    qrcode.make(passport_url).save(qr_buf, format="PNG")
    qr_buf.seek(0)
    qr_img = RLImage(qr_buf, width=24 * mm, height=24 * mm)

    serials = ", ".join(i.identifier_value for i in product.identifiers.all()[:2])
    warranty = product.coverage_warranty() if hasattr(product, "coverage_warranty") else None
    warranty_line = (
        f"Warranty to {warranty.end_date}" if warranty and warranty.end_date else "No warranty recorded"
    )
    texts = [
        Paragraph("SEALIT", white_brand),
        Paragraph(f"<b>{product.brand} {product.name} {product.model}</b>".strip(), white),
        Paragraph(serials or "No serial recorded", white_small),
        Paragraph(warranty_line, white_small),
        Paragraph(product.location or "", white_small),
        Paragraph("Scan for passport", white_small),
    ]
    # Stack text flowables vertically via a nested single-column table.
    text_table = Table([[t] for t in texts], colWidths=[44 * mm])
    text_table.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0),
                                    ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                                    ("TOPPADDING", (0, 0), (-1, -1), 1)]))
    card = Table([[qr_img, text_table]], colWidths=[30 * mm, 51 * mm])
    card.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#14181d")),
        ("ROUNDEDCORNERS", [4 * mm, 4 * mm, 4 * mm, 4 * mm]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 2 * mm),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2 * mm),
    ]))

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=(CARD_W_MM * mm, CARD_H_MM * mm), title=f"Sealit wallet card — {product.name}",
        leftMargin=2 * mm, rightMargin=2 * mm, topMargin=2 * mm, bottomMargin=2 * mm,
    )
    doc.build([card])
    buffer.seek(0)
    return buffer
