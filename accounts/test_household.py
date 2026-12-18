from django.test import Client, TestCase

from accounts.models import HouseholdMember, User
from audit.models import AuditEvent
from products.models import Product


def post(c, url, data=None):
    return c.post(url, data or {}, content_type="application/json")


class HouseholdTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("owner@x.com", "pw-Aa1!xyz", display_name="Olive")
        self.member = User.objects.create_user("member@x.com", "pw-Aa1!xyz")
        self.stranger = User.objects.create_user("stranger@x.com", "pw-Aa1!xyz")
        Product.objects.create(owner=self.owner, name="Owner TV")
        Product.objects.create(owner=self.member, name="Member Lamp")
        self.oc, self.mc, self.sc = Client(), Client(), Client()
        self.oc.force_login(self.owner)
        self.mc.force_login(self.member)
        self.sc.force_login(self.stranger)

    def join(self):
        post(self.oc, "/api/household/invite/", {"email": "member@x.com"})
        link = HouseholdMember.objects.get()
        post(self.mc, f"/api/household/accept/{link.pk}/")
        return link

    def names(self, c):
        return [p["name"] for p in c.get("/api/products/").json()["results"]]

    def test_invite_does_not_reveal_whether_email_has_account(self):
        a = post(self.oc, "/api/household/invite/", {"email": "nobody@x.com"}).json()
        b = post(self.oc, "/api/household/invite/", {"email": "member@x.com"}).json()
        self.assertEqual(a, b)

    def test_invited_but_not_accepted_cannot_switch(self):
        post(self.oc, "/api/household/invite/", {"email": "member@x.com"})
        r = post(self.mc, "/api/household/switch/", {"owner_id": self.owner.pk})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.names(self.mc), ["Member Lamp"])

    def test_stranger_cannot_switch(self):
        self.join()
        self.assertEqual(post(self.sc, "/api/household/switch/", {"owner_id": self.owner.pk}).status_code, 404)

    def test_member_sees_and_adds_to_owner_registry_then_switches_back(self):
        self.join()
        self.assertEqual(post(self.mc, "/api/household/switch/", {"owner_id": self.owner.pk}).status_code, 200)
        self.assertEqual(self.names(self.mc), ["Owner TV"])
        self.assertEqual(self.mc.get("/api/session/").json()["acting_as"]["name"], "Olive")
        post(self.mc, "/api/products/", {"name": "Added by member"})
        self.assertTrue(Product.objects.filter(owner=self.owner, name="Added by member").exists())
        post(self.mc, "/api/household/switch/", {"owner_id": None})
        self.assertEqual(self.names(self.mc), ["Member Lamp"])

    def test_sensitive_areas_blocked_while_acting(self):
        self.join()
        post(self.mc, "/api/household/switch/", {"owner_id": self.owner.pk})
        product = Product.objects.get(name="Owner TV")
        for method, url in (("get", "/api/profile/"), ("post", "/api/profile/"), ("get", "/api/export/"), ("get", "/api/sharing/"),
                            ("post", "/api/sharing/links/"), ("get", "/api/notifications/"), ("get", "/api/ownership/"),
                            ("get", "/api/gmail/status/"), ("post", f"/api/products/{product.pk}/resale-pack/")):
            self.assertEqual(getattr(self.mc, method)(url).status_code, 403, url)

    def test_removal_takes_effect_immediately(self):
        link = self.join()
        post(self.mc, "/api/household/switch/", {"owner_id": self.owner.pk})
        post(self.oc, f"/api/household/remove/{link.pk}/")
        self.assertEqual(self.names(self.mc), ["Member Lamp"])

    def test_actions_are_audited_with_the_real_actor(self):
        self.join()
        post(self.mc, "/api/household/switch/", {"owner_id": self.owner.pk})
        post(self.mc, "/api/products/", {"name": "X"})
        post(self.mc, f"/api/products/{Product.objects.get(name='X').pk}/archive/")
        self.assertTrue(any(e.metadata.get("acted_by") == "member@x.com" for e in AuditEvent.objects.all()))

    def test_only_the_two_parties_can_touch_a_link(self):
        link = self.join()
        self.assertEqual(post(self.sc, f"/api/household/remove/{link.pk}/").status_code, 404)
        self.assertEqual(post(self.oc, f"/api/household/accept/{link.pk}/").status_code, 404)  # owner can't accept for member
