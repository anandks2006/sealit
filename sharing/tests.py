import json
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from evidence.models import EvidenceAssociation
from evidence.services import create_evidence
from products.models import Product
from warranties.models import Warranty

from .models import PassportShare, ShareLink, hash_token


class ShareLinkTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="ada@example.com", password="x" * 12)
        self.product = Product.objects.create(owner=self.user, name="Camera", brand="Canon")
        Warranty.objects.create(product=self.product, provider="Canon", end_date=timezone.localdate() + timedelta(days=300))

    def make_link(self, **kw):
        defaults = {"permissions": ["identity"]}
        defaults.update(kw)
        return ShareLink.create_for(product=self.product, owner=self.user, **defaults)

    def public(self, raw):
        return self.client.get(f"/api/public/passports/{raw}/")

    def test_raw_token_never_stored(self):
        link, raw = self.make_link()
        self.assertNotEqual(link.token_hash, raw)
        self.assertEqual(link.token_hash, hash_token(raw))
        self.assertNotIn(raw, link.token_hash)

    def test_public_link_shows_only_permitted_sections(self):
        _link, raw = self.make_link(permissions=["identity"])
        response = self.public(raw)
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        self.assertEqual(data["product"]["name"], "Camera")
        self.assertNotIn("warranties", data)  # warranty exists but was not shared
        self.assertNotIn("purchases", data)

    def test_revoked_and_expired_links_denied(self):
        link, raw = self.make_link()
        link.revoke()
        self.assertEqual(self.public(raw).status_code, 404)
        _link2, raw2 = self.make_link(expires_at=timezone.now() - timedelta(days=1))
        self.assertEqual(self.public(raw2).status_code, 404)

    def test_max_views_enforced(self):
        _link, raw = self.make_link(max_views=1)
        self.assertEqual(self.public(raw).status_code, 200)
        self.assertEqual(self.public(raw).status_code, 404)

    def test_register_view_never_exceeds_max_views(self):
        """Regression: view_count used to be read-modify-write, so racing requests overshot max_views."""
        link, _raw = self.make_link(max_views=2)
        stale_copies = [ShareLink.objects.get(pk=link.pk) for _ in range(5)]  # all see view_count == 0
        results = [c.register_view() for c in stale_copies]
        self.assertEqual(results, [True, True, False, False, False])
        link.refresh_from_db()
        self.assertEqual(link.view_count, 2)

    def test_password_guessing_is_rate_limited(self):
        from django.core.cache import cache

        cache.clear()
        _link, raw = self.make_link(password="hunter2!")
        for _ in range(5):
            r = self.client.post(f"/api/public/passports/{raw}/unlock/",
                                 json.dumps({"password": "nope"}), content_type="application/json")
            self.assertEqual(r.status_code, 400)
        locked = self.client.post(f"/api/public/passports/{raw}/unlock/",
                                  json.dumps({"password": "hunter2!"}), content_type="application/json")
        self.assertEqual(locked.status_code, 429)  # even the right one is refused while locked
        cache.clear()

    def test_password_link_flow(self):
        _link, raw = self.make_link(password="hunter2!")
        response = self.public(raw)
        self.assertEqual(response.status_code, 401)
        self.assertTrue(response.json()["password_required"])
        self.assertNotIn("Camera", response.content.decode())
        wrong = self.client.post(f"/api/public/passports/{raw}/unlock/",
                                 json.dumps({"password": "wrong"}), content_type="application/json")
        self.assertEqual(wrong.status_code, 400)
        ok = self.client.post(f"/api/public/passports/{raw}/unlock/",
                              json.dumps({"password": "hunter2!"}), content_type="application/json")
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(self.public(raw).status_code, 200)

    def test_documents_not_exposed_unless_selected(self):
        evidence = create_evidence(self.user, title="Invoice", raw_text="Total 10", uploads=[
            SimpleUploadedFile("inv.txt", b"Total 10\n", content_type="text/plain")
        ])
        EvidenceAssociation.objects.create(evidence_item=evidence, product=self.product)
        attachment = evidence.attachments.first()

        # documents section permitted but file NOT in document_ids
        _l1, raw1 = self.make_link(permissions=["documents"], document_ids=[])
        self.assertEqual(self.client.get(f"/api/public/passports/{raw1}/files/{attachment.pk}/").status_code, 404)

        # file explicitly selected
        _l2, raw2 = self.make_link(permissions=["documents"], document_ids=[attachment.pk])
        response = self.client.get(f"/api/public/passports/{raw2}/files/{attachment.pk}/")
        self.assertEqual(response.status_code, 200)

        # owner later un-associates the document from the product: the old link must stop serving it
        EvidenceAssociation.objects.filter(evidence_item=evidence).delete()
        self.assertEqual(self.client.get(f"/api/public/passports/{raw2}/files/{attachment.pk}/").status_code, 404)


class RegisteredShareTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(email="ada@example.com", password="x" * 12)
        self.recipient = User.objects.create_user(email="sam@example.com", password="x" * 12)
        self.product = Product.objects.create(owner=self.owner, name="Drone", brand="DJI")

    def test_recipient_can_view_and_owner_revoke_stops_access(self):
        share = PassportShare.objects.create(
            product=self.product, owner=self.owner, recipient_user=self.recipient,
            recipient_email=self.recipient.email, permissions=["identity"],
        )
        self.client.force_login(self.recipient)
        response = self.client.get(f"/api/sharing/received/{share.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["product"]["name"], "Drone")
        share.revoke()
        self.assertEqual(self.client.get(f"/api/sharing/received/{share.pk}/").status_code, 404)

    def test_other_user_cannot_view_share_or_revoke_it(self):
        share = PassportShare.objects.create(
            product=self.product, owner=self.owner, recipient_user=self.recipient,
            recipient_email=self.recipient.email, permissions=["identity"],
        )
        stranger = User.objects.create_user(email="eve@example.com", password="x" * 12)
        self.client.force_login(stranger)
        self.assertEqual(self.client.get(f"/api/sharing/received/{share.pk}/").status_code, 404)
        self.assertEqual(self.client.post(f"/api/sharing/shares/{share.pk}/revoke/", {},
                                          content_type="application/json").status_code, 404)
