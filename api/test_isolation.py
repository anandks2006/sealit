"""Cross-user isolation sweep: every authenticated API route must refuse
another user's objects, and every non-public route must refuse anonymous
callers. Adding a route without handling both makes this test fail."""
import json
import re
from datetime import date, timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import get_resolver
from django.utils import timezone

from accounts.models import User
from evidence.services import create_evidence
from notifications.models import Notification
from ownership.models import OwnershipEvent, OwnershipEventType
from catalog.models import CategoryField, ProductCategory
from products.models import Product, ProductPhoto
from purchases.models import Purchase, PurchaseItem
from servicing.models import ServiceRecord
from sharing.models import PassportShare, ShareLink
from warranties.models import Warranty

SECRET = "ZZ-ALICE-PRIVATE-ZZ"
# evidence/share/ is the PWA share-target: anonymous POSTs get a login
# redirect (302, creates nothing) rather than 401 — covered by its own test.
PUBLIC = ("session/", "login/", "logout/", "register/", "password-reset/", "public/passports/", "evidence/share/")
def text(r):
    if getattr(r, "streaming", False):
        return b"".join(r.streaming_content).decode("utf-8", "ignore")
    return r.content.decode("utf-8", "ignore")


PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64


class IsolationSweep(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user("alice@x.com", "pw-Aa1!xyz", display_name=SECRET)
        cls.bob = User.objects.create_user("bob@x.com", "pw-Aa1!xyz")
        p = cls.product = Product.objects.create(owner=cls.alice, name=SECRET, brand=SECRET)
        cls.purchase = Purchase.objects.create(owner=cls.alice, retailer_name=SECRET, purchase_date=date.today(), total="10.00")
        PurchaseItem.objects.create(purchase=cls.purchase, description=SECRET, product=p)
        cls.warranty = Warranty.objects.create(product=p, provider=SECRET, end_date=date.today() + timedelta(days=100))
        cls.service = ServiceRecord.objects.create(product=p, service_date=date.today(), provider=SECRET)
        cls.event = OwnershipEvent.objects.create(product=p, event_type=OwnershipEventType.GIFT_RECEIVED if hasattr(OwnershipEventType, "GIFT_RECEIVED") else list(OwnershipEventType)[0],
                                                  event_date=date.today(), description=SECRET, recorded_by=cls.alice)
        cls.note = Notification.objects.create(user=cls.alice, title=SECRET)
        cls.evidence = create_evidence(cls.alice, title=SECRET, evidence_type="PURCHASE_INVOICE", source_type="MANUAL_UPLOAD",
                                       raw_text="", uploads=[SimpleUploadedFile("r.png", PNG, content_type="image/png")]) if False else \
            create_evidence(cls.alice, title=SECRET, evidence_type="PURCHASE_INVOICE", source_type="PASTED_TEXT", raw_text=SECRET + " total 5", uploads=[])
        cls.link, cls.raw = ShareLink.create_for(product=p, owner=cls.alice, permissions=["identity"])
        cls.share = PassportShare.objects.create(product=p, owner=cls.alice, recipient_email="someone@else.com", permissions=["identity"])
        cls.photo = ProductPhoto.objects.create(product=p, image=SimpleUploadedFile("iso.png", PNG, content_type="image/png"))
        cls.category = ProductCategory.objects.create(name="IsoCategory")
        CategoryField.objects.create(category=cls.category, name="IsoField", field_type="TEXT")

    def routes(self):
        out = []
        def walk(patterns, prefix=""):
            for pat in patterns:
                s = prefix + str(pat.pattern)
                if hasattr(pat, "url_patterns"):
                    walk(pat.url_patterns, s)
                else:
                    out.append(s)
        walk(get_resolver().url_patterns)
        return [r.lstrip("^") for r in out if r.lstrip("^").startswith("api/")]

    def fill(self, route, attachment=None):
        """Substitute path params with Alice's real ids (guessing by the route's resource)."""
        ids = {"products": self.product.pk, "purchases": self.purchase.pk, "evidence": self.evidence.pk,
               "links": self.link.pk, "shares": self.share.pk, "received": self.share.pk,
               "notifications": self.note.pk, "transfers": self.event.pk}
        resource = re.findall(r"([a-z]+)/<int:pk>", route)
        pk = ids.get(resource[0], 1) if resource else 1
        path = re.sub(r"<int:pk>", str(pk), route)
        path = re.sub(r"<int:aid>", str(attachment or 1), path)
        path = re.sub(r"<str:action>", "accept", path)
        path = re.sub(r"<str:token>", self.raw, path)
        path = re.sub(r"<int:photoid>", str(self.photo.pk), path)
        path = re.sub(r"<int:category_id>", str(self.category.pk), path)
        path = re.sub(r"<int:[a-z_]+>", "1", path)  # any future int converters: hit the real route, never the SPA fallthrough
        return "/" + path

    def test_anonymous_gets_401_on_private_routes(self):
        anon = Client()
        bad = []
        for route in self.routes():
            if route.removeprefix("api/").startswith(PUBLIC):
                continue
            for m in ("get", "post"):
                r = getattr(anon, m)(self.fill(route), data="{}", content_type="application/json") if m == "post" else anon.get(self.fill(route))
                if r.status_code not in (401, 403, 405):
                    bad.append((m, route, r.status_code))
        self.assertEqual(bad, [])

    def test_bob_cannot_reach_alices_objects(self):
        bob = Client()
        bob.login(username="bob@x.com", password="pw-Aa1!xyz")
        bad = []
        for route in self.routes():
            if route.removeprefix("api/").startswith(PUBLIC):
                continue
            if "delete-account" in route or "logout" in route or "password" in route or "set-password" in route:
                continue  # acts on Bob himself
            if route.endswith("tokens/<int:pk>/revoke/"):
                continue  # Bob's own token (created by the POST /api/tokens/ sweep step above) revokes fine; foreign-token revoke 404 is asserted in the token lifecycle test
            for m in ("get", "post"):
                url = self.fill(route)
                r = bob.get(url) if m == "get" else bob.post(url, "{}", content_type="application/json")
                body_text = text(r)
                if SECRET in body_text or "alice@x.com" in body_text:
                    bad.append(("LEAK", m, route, r.status_code))
                if "<int:pk>" in route and r.status_code == 200:
                    bad.append(("200-on-foreign-object", m, route))
        self.assertEqual(bad, [])
        # Alice's data is unchanged after Bob's POST attempts
        self.product.refresh_from_db(); self.share.refresh_from_db(); self.link.refresh_from_db()
        self.assertEqual(self.product.current_status, "ACTIVE")
        self.assertEqual(self.share.status, "ACTIVE"); self.assertEqual(self.link.status, "ACTIVE")
        self.assertTrue(Notification.objects.get(pk=self.note.pk).read_at is None)

    def test_list_endpoints_never_include_other_users_rows(self):
        bob = Client(); bob.login(username="bob@x.com", password="pw-Aa1!xyz")
        for url in ("today/", "products/", "purchases/", "warranties/", "service/", "ownership/", "evidence/", "sharing/", "notifications/", "profile/", "export/", "gmail/status/"):
            r = bob.get("/api/" + url)
            self.assertNotIn(SECRET, text(r), url)
