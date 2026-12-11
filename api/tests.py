from django.test import Client, TestCase

from accounts.models import User
from products.models import Product


class ApiTests(TestCase):
    def setUp(self):
        self.a = User.objects.create_user("a@x.com", "pw-Aa1!xyz")
        self.b = User.objects.create_user("b@x.com", "pw-Aa1!xyz")
        self.p = Product.objects.create(owner=self.b, name="Secret")

    def test_requires_auth(self):
        for url in ("/api/today/", "/api/products/", "/api/warranties/"):
            self.assertEqual(self.client.get(url).status_code, 401)

    def test_login_scoping_and_create(self):
        c = Client(enforce_csrf_checks=True)
        c.get("/api/session/")
        tok = c.cookies["csrftoken"].value
        h = {"HTTP_X_CSRFTOKEN": tok, "content_type": "application/json"}
        self.assertEqual(c.post("/api/login/", {"email": "a@x.com", "password": "bad"}, **h).status_code, 400)
        self.assertEqual(c.post("/api/login/", {"email": "a@x.com", "password": "pw-Aa1!xyz"}, **h).status_code, 200)
        tok = c.cookies["csrftoken"].value
        h["HTTP_X_CSRFTOKEN"] = tok
        self.assertEqual(c.get(f"/api/products/{self.p.pk}/").status_code, 404)
        self.assertEqual(c.post("/api/products/", {"name": "Lamp"}, **h).status_code, 201)
        self.assertEqual([r["name"] for r in c.get("/api/products/").json()["results"]], ["Lamp"])
        self.assertEqual(c.get("/api/today/").json()["counts"]["products"], 1)
        self.assertEqual(c.post("/api/products/", {"name": "x"}, content_type="application/json").status_code, 403)


class EvidenceApiTests(TestCase):
    def setUp(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.u = User.objects.create_user("e@x.com", "pw-Aa1!xyz")
        self.o = User.objects.create_user("o@x.com", "pw-Aa1!xyz")
        self.c = Client()
        self.c.login(username="e@x.com", password="pw-Aa1!xyz")
        self.up = SimpleUploadedFile

    def test_text_evidence_to_accepted_with_product_and_warranty(self):
        r = self.c.post("/api/evidence/", {"raw_text": "TechWorld\nInvoice INV-1\nTotal 899.00\nDate 2026-01-05", "evidence_type": "PURCHASE_INVOICE"})
        self.assertEqual(r.status_code, 201, r.content)
        pk = r.json()["id"]
        self.assertEqual(r.json()["status"], "NEEDS_REVIEW")
        d = self.c.get(f"/api/evidence/{pk}/").json()
        self.assertIn("types", d)
        body = {"evidence_type": "PURCHASE_INVOICE", "retailer": "TechWorld", "purchase_date": "2026-01-05", "total": "899.00",
                "create_purchase": True, "new_product_name": "Camera", "warranty_months": 24}
        ok = self.c.post(f"/api/evidence/{pk}/review/", body, content_type="application/json")
        self.assertEqual(ok.status_code, 200, ok.content)
        self.assertEqual(ok.json()["warranty_end"], "2028-01-05")
        self.assertEqual(self.u.products.count(), 1)
        self.assertEqual(self.c.post(f"/api/evidence/{pk}/review/", body, content_type="application/json").status_code, 400)

    def test_scoping_and_validation(self):
        self.assertEqual(self.c.post("/api/evidence/", {}).status_code, 400)
        bad = self.up("x.jpg", b"not an image", content_type="image/jpeg")
        self.assertEqual(self.c.post("/api/evidence/", {"files": bad}).status_code, 400)
        r = self.c.post("/api/evidence/", {"raw_text": "Shop total 5"})
        pk = r.json()["id"]
        other = Client(); other.login(username="o@x.com", password="pw-Aa1!xyz")
        self.assertEqual(other.get(f"/api/evidence/{pk}/").status_code, 404)
        self.assertEqual(other.post(f"/api/evidence/{pk}/review/", {"action": "reject"}, content_type="application/json").status_code, 404)
        self.assertEqual(other.get("/api/evidence/").json()["results"], [])
