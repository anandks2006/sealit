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
