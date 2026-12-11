"""Demo seed. Uses DATABASE_URL if set (screenshot capture uses a TEMP
sqlite file so the real dev database is untouched); with no DATABASE_URL
it seeds the normal development database (db.sqlite3)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django

django.setup()

from django.core.management import call_command

call_command("migrate", verbosity=0)

import io
import json
from datetime import timedelta
from decimal import Decimal

from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from accounts.models import User
from catalog.models import ProductCategory
from evidence.services import accept_review, create_evidence
from integrations.gmail_service import is_configured  # noqa: F401 (smoke)
from notifications.models import Notification
from notifications.services import notify
from ownership.models import OwnershipEventType
from ownership.services import create_transfer, record_ownership_event
from products.models import Product, ProductIdentifier
from purchases.models import Purchase, PurchaseItem
from servicing.models import ServiceRecord
from sharing.models import ShareLink
from warranties.models import Warranty

today = timezone.localdate()

demo = User.objects.create_user(email="demo@sealit.local", password="DemoPass!123", display_name="Demo User")
sender = User.objects.create_user(email="sender@sealit.local", password="DemoPass!123", display_name="Sam Sender")

electronics = ProductCategory.objects.get(name="Electronics")

# Product photo (generated locally): a drawn camera placeholder, clearly
# labelled as a demo image the user replaces with a real photo.
from PIL import Image, ImageDraw, ImageFont


def _demo_camera_photo():
    img = Image.new("RGB", (1200, 800), (16, 26, 23))
    draw = ImageDraw.Draw(img)
    for y in range(800):  # subtle vertical gradient
        shade = int(18 + 22 * y / 800)
        draw.line([(0, y), (1200, y)], fill=(10, shade + 8, shade + 4))
    gold = (185, 127, 22)
    # Camera body + top plate + viewfinder hump
    draw.rounded_rectangle((230, 250, 970, 610), radius=36, fill=(28, 44, 39), outline=(95, 125, 112), width=3)
    draw.rounded_rectangle((230, 250, 970, 315), radius=24, fill=(37, 56, 49))
    draw.polygon([(520, 252), (562, 178), (638, 178), (680, 252)], fill=(37, 56, 49))
    draw.rectangle((575, 198, 625, 228), fill=gold)
    draw.rounded_rectangle((878, 335, 970, 610), radius=30, fill=(21, 35, 30), outline=(80, 105, 95), width=2)
    # Controls: mode dial + shutter
    draw.ellipse((268, 262, 322, 306), outline=(200, 205, 200), width=4)
    draw.rectangle((902, 256, 948, 280), fill=gold)
    # Lens: outer barrel, gold ring (brand accent), glass + highlight
    cx, cy = 555, 432
    draw.ellipse((cx - 152, cy - 152, cx + 152, cy + 152), fill=(22, 28, 26), outline=(205, 210, 205), width=6)
    draw.ellipse((cx - 120, cy - 120, cx + 120, cy + 120), outline=gold, width=9)
    draw.ellipse((cx - 94, cy - 94, cx + 94, cy + 94), fill=(11, 17, 23))
    draw.ellipse((cx - 56, cy - 56, cx + 56, cy + 56), fill=(17, 31, 43))
    draw.ellipse((cx - 38, cy - 48, cx - 4, cy - 14), fill=(96, 138, 168))
    draw.ellipse((cx + 18, cy + 22, cx + 30, cy + 34), fill=(140, 175, 200))
    try:
        title_font = ImageFont.truetype("arialbd.ttf", 56)
        sub_font = ImageFont.truetype("arial.ttf", 27)
    except OSError:
        title_font = sub_font = ImageFont.load_default()
    draw.text((58, 652), "Canon EOS R50", font=title_font, fill=(236, 241, 238))
    draw.text((60, 726), "Demo product photo - replace with your own", font=sub_font, fill=(152, 168, 160))
    return img


photo_buf = io.BytesIO()
_demo_camera_photo().save(photo_buf, format="PNG")

camera = Product.objects.create(
    owner=demo, category=electronics, name="EOS R50 Camera", brand="Canon", model="EOS R50",
    manufacturer="Canon Inc.", model_number="EOS R50 (26.2MP)", description="Mirrorless camera kit with 18-45mm lens.",
    acquisition_type="PURCHASED_NEW", acquisition_date=today - timedelta(days=40),
)
camera.image.save("camera.png", ContentFile(photo_buf.getvalue()), save=True)
ProductIdentifier.objects.create(product=camera, identifier_type="SERIAL", identifier_value="CANNONR50-2026-0042")
ProductIdentifier.objects.create(product=camera, identifier_type="BARCODE", identifier_value="4549292197905")

lens = Product.objects.create(owner=demo, category=electronics, name="RF-S 18-45mm Lens", brand="Canon", model="RF-S 18-45mm", acquisition_type="PURCHASED_NEW", acquisition_date=today - timedelta(days=40))
watch = Product.objects.create(owner=demo, name="Heritage Watch", brand="Seiko", model="Presage", acquisition_type="GIFT", acquisition_date=today - timedelta(days=200))
record_ownership_event(watch, recorded_by=demo, event_type=OwnershipEventType.INITIAL_ACQUISITION,
                       event_date=today - timedelta(days=200), previous_owner_description="Aunt May", new_owner_description="Demo User")

purchase = Purchase.objects.create(
    owner=demo, retailer_name="TechWorld", invoice_number="INV-1001", order_number="ORD-7781",
    purchase_date=today - timedelta(days=40), currency="USD", subtotal=Decimal("1150"),
    tax=Decimal("57.50"), delivery_charge=Decimal("0"), total=Decimal("1207.50"), payment_method="Card",
)
PurchaseItem.objects.create(purchase=purchase, product=camera, description="Canon EOS R50 body", quantity=1, unit_price=Decimal("899"))
PurchaseItem.objects.create(purchase=purchase, product=lens, description="RF-S 18-45mm lens", quantity=1, unit_price=Decimal("251"))

warranty_main = Warranty.objects.create(product=camera, provider="Canon", coverage_type="MANUFACTURER", reference_number="CN-2026-1188", start_date=today - timedelta(days=40), end_date=today + timedelta(days=325), claim_contact="support@canon.example")
warranty_ext = Warranty.objects.create(product=camera, provider="TechWorld Care", coverage_type="EXTENDED", reference_number="TW-EXT-55", start_date=today - timedelta(days=40), end_date=today + timedelta(days=10))

ServiceRecord.objects.create(product=camera, service_type="REPAIR", service_date=today - timedelta(days=6), provider="FixIt Camera Service", service_centre="Downtown", problem_description="Focus hunting in low light", diagnosis="Firmware bug", work_performed="Firmware updated to 1.4.1; sensor cleaned.", parts_replaced="None", cost=Decimal("45.00"), currency="USD")

# Evidence needing review (pasted SMS receipt, auto-extracted candidates)
sms = create_evidence(demo, title="SMS invoice — TechWorld", evidence_type="PURCHASE_INVOICE", source_type="SMS_PASTE",
                      raw_text="TechWorld\nInvoice No: INV-1001\nDate: 2026-11-01\nCanon EOS R50 x1  899.00\nSubtotal: 1150.00\nVAT: 57.50\nGrand Total: 1207.50 USD\n")
from ocr_engine.pipeline import process_evidence_item

process_evidence_item(sms)

# Accepted invoice file linked to the camera
invoice = create_evidence(demo, title="Invoice INV-1001 (scan)", evidence_type="PURCHASE_INVOICE", source_type="MANUAL_UPLOAD",
                          uploads=[SimpleUploadedFile("invoice.txt", b"TechWorld Invoice INV-1001\nTotal 1207.50 USD\n", content_type="text/plain")])
process_evidence_item(invoice)
accept_review(invoice, demo, reviewed={"retailer": "TechWorld", "invoice_number": "INV-1001", "total": "1207.50", "currency": "USD", "line_items": []}, product=camera, purchase=purchase)

# Pending incoming transfer (sender -> demo)
drone = Product.objects.create(owner=sender, name="DJI Mini Drone", brand="DJI", model="Mini 4K")
create_transfer(drone, sender=sender, recipient=demo, event_type=OwnershipEventType.GIFT, event_date=today, description="Birthday gift — yours if you want it!")

notify(demo, Notification.Type.CUSTOM, "Welcome to Sealit", "This is a demo account seeded for screenshots.", dedup_key="demo-welcome")

link, raw_token = ShareLink.create_for(product=camera, owner=demo, permissions=["identity", "image", "identifiers", "warranty"], document_ids=[])

info = {
    "camera_id": camera.pk,
    "purchase_id": purchase.pk,
    "warranty_id": warranty_main.pk,
    "warranty_ext_id": warranty_ext.pk,
    "evidence_review_id": sms.pk,
    "evidence_detail_id": invoice.pk,
    "share_token": raw_token,
}
out_path = os.path.join(os.path.dirname(__file__), "_demo_info.json")
with open(out_path, "w", encoding="utf-8") as fh:
    json.dump(info, fh)
print("seeded:", info)
