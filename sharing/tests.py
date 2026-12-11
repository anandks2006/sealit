from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from evidence.services import create_evidence
from evidence.models import EvidenceAssociation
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

    def test_raw_token_never_stored(self):
        link, raw = self.make_link()
        self.assertNotEqual(link.token_hash, raw)
        self.assertEqual(link.token_hash, hash_token(raw))
        self.assertNotIn(raw, link.token_hash)

    def test_public_link_shows_only_permitted_sections(self):
        _link, raw = self.make_link(permissions=["identity"])
        response = self.client.get(reverse("sharing:public_link", args=[raw]))
        self.assertContains(response, "Camera")
        self.assertNotContains(response, "Warranty &amp; coverage")
        self.assertNotContains(response, "Canon covering")  # sanity: no stray warranty body text markers
        response = self.client.get(reverse("sharing:public_link", args=[raw]))
        # full warranty section absent even though a warranty exists
        self.assertNotContains(response, "provider not recorded")

    def test_revoked_and_expired_links_denied(self):
        link, raw = self.make_link()
        url = reverse("sharing:public_link", args=[raw])
        link.revoke()
        self.assertEqual(self.client.get(url).status_code, 404)

        link2, raw2 = self.make_link(expires_at=timezone.now() - timedelta(days=1))
        self.assertEqual(self.client.get(reverse("sharing:public_link", args=[raw2])).status_code, 404)

    def test_max_views_enforced(self):
        _link, raw = self.make_link(max_views=1)
        url = reverse("sharing:public_link", args=[raw])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(url).status_code, 404)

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
        url = reverse("sharing:public_link", args=[raw])
        for _ in range(5):
            self.assertContains(self.client.post(url, {"password": "nope"}), "Incorrect password")
        locked = self.client.post(url, {"password": "hunter2!"})  # even the right one is refused while locked
        self.assertEqual(locked.status_code, 429)
        cache.clear()

    def test_password_link_flow(self):
        _link, raw = self.make_link(password="hunter2!")
        url = reverse("sharing:public_link", args=[raw])
        response = self.client.get(url)
        self.assertContains(response, "password-protected")
        self.assertNotContains(response, "Camera")
        response = self.client.post(url, {"password": "wrong"})
        self.assertContains(response, "Incorrect password")
        response = self.client.post(url, {"password": "hunter2!"})
        self.assertContains(response, "Camera")

    def test_documents_not_exposed_unless_selected(self):
        evidence = create_evidence(self.user, title="Invoice", raw_text="Total 10", uploads=[
            SimpleUploadedFile("inv.txt", b"Total 10\n", content_type="text/plain")
        ])
        EvidenceAssociation.objects.create(evidence_item=evidence, product=self.product)
        attachment = evidence.attachments.first()

        # documents section permitted but file NOT in document_ids
        _l1, raw1 = self.make_link(permissions=["documents"], document_ids=[])
        self.assertEqual(self.client.get(reverse("sharing:public_link_file", args=[raw1, attachment.pk])).status_code, 404)

        # file explicitly selected
        _l2, raw2 = self.make_link(permissions=["documents"], document_ids=[attachment.pk])
        response = self.client.get(reverse("sharing:public_link_file", args=[raw2, attachment.pk]))
        self.assertEqual(response.status_code, 200)

        # owner later un-associates the document from the product: the old link must stop serving it
        EvidenceAssociation.objects.filter(evidence_item=evidence).delete()
        self.assertEqual(self.client.get(reverse("sharing:public_link_file", args=[raw2, attachment.pk])).status_code, 404)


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
        response = self.client.get(reverse("sharing:recipient_passport", args=[share.pk]))
        self.assertContains(response, "Drone")
        share.revoke()
        self.assertEqual(self.client.get(reverse("sharing:recipient_passport", args=[share.pk])).status_code, 404)

    def test_other_user_cannot_view_share_or_revoke_it(self):
        share = PassportShare.objects.create(
            product=self.product, owner=self.owner, recipient_user=self.recipient,
            recipient_email=self.recipient.email, permissions=["identity"],
        )
        stranger = User.objects.create_user(email="eve@example.com", password="x" * 12)
        self.client.force_login(stranger)
        self.assertEqual(self.client.get(reverse("sharing:recipient_passport", args=[share.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("sharing:revoke_share", args=[share.pk])).status_code, 404)
