"""Local PDF passport generation with ReportLab (PRD 4.10 PASS-04/05, 9.1).

Only owner-selected sections are rendered. No network, no cloud service.
"""
import io
from html import escape as _esc

from django.utils import timezone


def _money(value, currency):
    if value is None:
        return "—"
    return f"{currency or ''} {value}".strip()


def generate_passport_pdf(product, sections, context=None, passport_url=None):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Image as RLImage
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    if context is None:
        from .services import build_passport_context

        context = build_passport_context(product)

    buffer = io.BytesIO()
    styles = getSampleStyleSheet()
    doc = SimpleDocTemplate(buffer, pagesize=A4, title=f"Sealit passport — {product.name}")
    story = []
    story.append(Paragraph("Sealit — Product Passport", styles["Title"]))
    story.append(Paragraph(f"Generated {timezone.localdate().isoformat()}", styles["Normal"]))
    story.append(Spacer(1, 12))

    def section(title, rows):
        story.append(Paragraph(title, styles["Heading2"]))
        table_data = [[Paragraph(f"<b>{k}</b>", styles["Normal"]), Paragraph(_esc(str(v)) if v not in (None, "") else "Not recorded", styles["Normal"])] for k, v in rows]
        table = Table(table_data, colWidths=[160, 340])
        table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, "#999999"), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.append(table)
        story.append(Spacer(1, 10))

    if "identity" in sections:
        section("Product identity", [
            ("Name", product.name), ("Brand", product.brand), ("Model", product.model),
            ("Manufacturer", product.manufacturer), ("Model number", product.model_number),
            ("Category", product.category.name if product.category_id else ""),
            ("Status", product.get_current_status_display()),
        ])
    if "image" in sections and product.image:
        try:
            story.append(Paragraph("Product image", styles["Heading2"]))
            from PIL import Image as PILImage

            with PILImage.open(product.image.path) as im:
                im.thumbnail((480, 360))
                tmp = io.BytesIO()
                im.convert("RGB").save(tmp, format="JPEG")
                tmp.seek(0)
                story.append(RLImage(tmp, width=320, height=240))
            story.append(Spacer(1, 10))
        except Exception:
            story.append(Paragraph("Product image could not be embedded.", styles["Normal"]))
    if "identifiers" in sections:
        rows = [(i.get_identifier_type_display(), i.identifier_value) for i in context["identifiers"]] or [("Identifiers", "None recorded")]
        section("Identifiers", rows)
    if "acquisition" in sections:
        section("Acquisition", [
            ("Method", product.get_acquisition_type_display()),
            ("Date", product.acquisition_date or ""),
            ("Current owner (as recorded)", context["current_owner"]),
        ])
    if "purchase" in sections:
        if context["purchases"]:
            for purchase in context["purchases"]:
                section("Purchase details", [
                    ("Retailer", purchase.retailer_name), ("Invoice number", purchase.invoice_number),
                    ("Order number", purchase.order_number), ("Date", purchase.purchase_date or ""),
                    ("Total", _money(purchase.total, purchase.currency)),
                ])
        else:
            section("Purchase details", [("Purchase", "No purchase record linked")])
    if "documents" in sections:
        lines = []
        for link in context["evidence_links"]:
            evidence = link.evidence_item
            lines.append((evidence.get_evidence_type_display(), evidence.title or evidence.file_name if hasattr(evidence, "file_name") else evidence.title))
        section("Supporting documents", lines or [("Documents", "None linked")])
    if "warranty" in sections:
        rows = [(w.get_coverage_type_display(), f"{w.provider or '—'} · {w.effective_status} · ends {w.end_date or 'unknown'}") for w in context["warranties"]] or [("Warranty", "None recorded")]
        section("Warranty and coverage", rows)
    if "service" in sections:
        rows = [(str(s.service_date), f"{s.get_service_type_display()} — {s.provider or ''} {s.work_performed or s.problem_description or ''}".strip()) for s in context["services"]] or [("Service history", "None recorded")]
        section("Service history", rows)
    if "ownership" in sections:
        rows = [(str(e.event_date), f"{e.get_event_type_display()} — {e.new_owner_description or ''}".strip()) for e in context["ownership_events"]] or [("Ownership history", "None recorded")]
        section("Ownership history", rows)

    if passport_url:
        try:
            import qrcode

            qr_image = qrcode.make(passport_url)
            qr_buffer = io.BytesIO()
            qr_image.save(qr_buffer, format="PNG")
            qr_buffer.seek(0)
            story.append(Paragraph("Digital passport", styles["Heading2"]))
            story.append(RLImage(qr_buffer, width=110, height=110))
            story.append(Paragraph("Scan to open this product's digital passport (owner sign-in required).", styles["Normal"]))
            story.append(Spacer(1, 10))
        except Exception:
            pass  # QR is a convenience: the passport is complete without it

    story.append(Paragraph(
        "This passport summarises records held by the owner in Sealit. "
        "Information marked as recorded by the user or extracted from documents "
        "has not been independently verified by Sealit.",
        styles["Normal"],
    ))
    doc.build(story)
    buffer.seek(0)
    return buffer
