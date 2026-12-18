"""Warranty Claim Kit PDF: a ready-to-send packet (letter + purchase +
warranty + service timeline + supporting documents) generated locally.

Design choice (2026-12-17): full packet, not letter-only — claims fail on
missing documents more often than on missing words.
"""
import io
from html import escape as _esc

from django.utils import timezone

from .services import build_passport_context


def _image_block(path, caption, max_w=460, max_h=340):
    """Thumbnail an image file for embedding; None on any failure."""
    try:
        from PIL import Image as PILImage
        from reportlab.platypus import Image as RLImage
        from reportlab.platypus import Paragraph

        with PILImage.open(path) as im:
            im.thumbnail((max_w * 2, max_h * 2))
            buf = io.BytesIO()
            im.convert("RGB").save(buf, format="JPEG", quality=80)
            buf.seek(0)
            img = RLImage(buf, width=min(max_w, im.width), height=min(max_h, im.height))
            img.hAlign = "CENTER"
            return [img, Paragraph(caption, _small_style())]
    except Exception:
        return []


_styles = None


def _small_style():
    global _styles
    if _styles is None:
        from reportlab.lib.styles import getSampleStyleSheet

        _styles = getSampleStyleSheet()
    return _styles["Normal"]


def _pick_warranty(ctx):
    warranties = ctx["warranties"]
    if not warranties:
        return None
    for w in warranties:
        if w.effective_status in ("ACTIVE", "EXPIRING_SOON", "CLAIM_IN_PROGRESS", "CLAIM_SUBMITTED"):
            return w
    return warranties[0]


def generate_claim_kit_pdf(product, *, warranty=None, claim=None, issue=""):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    ctx = build_passport_context(product)
    warranty = warranty or _pick_warranty(ctx)
    owner = product.owner
    owner_name = owner.display_name or owner.email
    styles = getSampleStyleSheet()
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, title=f"Warranty claim kit — {product.name}")
    story = []

    def table(rows):
        data = [[Paragraph(f"<b>{k}</b>", styles["Normal"]),
                 Paragraph(_esc(str(v)) if v not in (None, "") else "Not recorded", styles["Normal"])] for k, v in rows]
        t = Table(data, colWidths=[150, 350])
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, "#999999"), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        return t

    def heading(text):
        story.append(Paragraph(text, styles["Heading2"]))

    story.append(Paragraph("Warranty Claim Kit", styles["Title"]))
    story.append(Spacer(1, 10))

    # ---- Claim letter -------------------------------------------------
    heading("Claim letter")
    provider = (warranty.provider if warranty else "") or "Warranty provider"
    contact = warranty.claim_contact if warranty else ""
    serials = ", ".join(i.identifier_value for i in ctx["identifiers"]) or "not recorded"
    letter_lines = [
        f"Date: {timezone.localdate().isoformat()}",
        "",
        f"To: {provider}" + (f" ({contact})" if contact else ""),
        f"From: {owner_name} <{owner.email}>",
        "",
        f"Subject: Warranty claim — {product.brand} {product.name} {product.model} (serial/IMEI: {serials})",
        "",
        "Dear Sir/Madam,",
        "",
    ]
    purchase = ctx["purchases"][0] if ctx["purchases"] else None
    if purchase:
        letter_lines.append(
            f"I purchased this product on {purchase.purchase_date or 'an unrecorded date'} from "
            f"{purchase.retailer_name or 'the seller'}"
            + (f" (invoice {purchase.invoice_number})" if purchase.invoice_number else "") + ".")
    if warranty:
        letter_lines.append(
            f"It is covered by {warranty.get_coverage_type_display()} reference "
            f"{warranty.reference_number or 'on file'}"
            + (f", {warranty.start_date} to {warranty.end_date}" if warranty.start_date and warranty.end_date else "")
            + f" (current status: {warranty.effective_status_label}).")
    if claim:
        letter_lines.append(f"Claim reference: {claim.claim_reference or claim.pk} (submitted {claim.submitted_at}).")
    letter_lines += ["", "Issue:", (issue or "(Describe the issue here before sending.)"), "",
                     "Enclosed: purchase summary, warranty details, service history and supporting documents.",
                     "Please advise the next steps for repair or replacement under this coverage.", "",
                     "Kind regards,", f"{owner_name}"]
    for line in letter_lines:
        story.append(Paragraph(_esc(line) or "&nbsp;", styles["Normal"]))
    story.append(Spacer(1, 12))

    # ---- Product & purchase -------------------------------------------
    heading("Product and purchase")
    rows = [("Product", f"{product.brand} {product.name} {product.model}".strip()),
            ("Manufacturer", product.manufacturer), ("Model number", product.model_number),
            ("Identifiers", serials)]
    if purchase:
        rows += [("Retailer", purchase.retailer_name), ("Invoice", purchase.invoice_number),
                 ("Order", purchase.order_number), ("Purchase date", purchase.purchase_date),
                 ("Total", f"{purchase.currency} {purchase.total}" if purchase.total is not None else "")]
    story.append(table(rows))
    story.append(Spacer(1, 10))
    if product.image:
        try:
            story += _image_block(product.image.path, "Product photograph")
            story.append(Spacer(1, 8))
        except Exception:
            pass

    # ---- Warranty ------------------------------------------------------
    heading("Warranty coverage")
    if warranty:
        story.append(table([
            ("Provider", warranty.provider), ("Coverage", warranty.get_coverage_type_display()),
            ("Reference", warranty.reference_number), ("Status", warranty.effective_status_label),
            ("Start", warranty.start_date), ("End", warranty.end_date),
            ("Claim contact", warranty.claim_contact), ("Terms", warranty.terms), ("Exclusions", warranty.exclusions),
        ]))
    else:
        story.append(Paragraph("No warranty/coverage recorded for this product.", styles["Normal"]))
    story.append(Spacer(1, 10))

    # ---- Service timeline ----------------------------------------------
    heading("Service and repair history")
    if ctx["services"]:
        data = [[Paragraph("<b>Date</b>", styles["Normal"]), Paragraph("<b>Service</b>", styles["Normal"]),
                 Paragraph("<b>Details</b>", styles["Normal"])]]
        for s in ctx["services"]:
            details = " ".join(x for x in [s.provider, s.work_performed or s.problem_description] if x)
            data.append([Paragraph(_esc(str(s.service_date)), styles["Normal"]),
                         Paragraph(_esc(s.get_service_type_display()), styles["Normal"]),
                         Paragraph(_esc(details) or "—", styles["Normal"])])
        t = Table(data, colWidths=[90, 130, 280])
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, "#999999"), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.append(t)
    else:
        story.append(Paragraph("No service history recorded.", styles["Normal"]))
    story.append(Spacer(1, 10))

    # ---- Ownership -------------------------------------------------------
    heading("Ownership")
    story.append(Paragraph(_esc(f"Current owner (as recorded): {ctx['current_owner']}"), styles["Normal"]))
    for e in ctx["ownership_events"]:
        story.append(Paragraph(
            _esc(f"{e.event_date} · {e.get_event_type_display()} · {e.new_owner_description or '—'} "
                 f"({e.get_confirmation_status_display()})"), styles["Normal"]))
    story.append(Spacer(1, 10))

    # ---- Supporting documents ------------------------------------------
    heading("Supporting documents")
    embedded = 0
    if ctx["evidence_links"]:
        for link in ctx["evidence_links"]:
            ev = link.evidence_item
            story.append(Paragraph(_esc(f"{ev.get_evidence_type_display()} — {ev.title or 'Evidence'}"), styles["Normal"]))
            for att in ev.attachments.all():
                story.append(Paragraph(f"&nbsp;&nbsp;· {_esc(att.file_name)}", styles["Normal"]))
                if att.is_image and embedded < 3:
                    blocks = _image_block(att.original_file.path, _esc(f"{ev.get_evidence_type_display()} — {att.file_name}"))
                    if blocks:
                        story += blocks
                        embedded += 1
                        story.append(Spacer(1, 6))
    else:
        story.append(Paragraph("No supporting documents linked.", styles["Normal"]))
    story.append(Spacer(1, 12))
    story.append(Paragraph(
        "Generated by Sealit from the owner's records. User-entered or document-extracted "
        "information has not been independently verified by Sealit.", styles["Normal"]))

    doc.build(story)
    buffer.seek(0)
    return buffer
