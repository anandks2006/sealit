import json

from django.test import TestCase

from accounts.models import User

from .models import Product, ProductIdentifier
from .services import product_health


class ProductTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="ada@example.com", password="x" * 12)
        self.other = User.objects.create_user(email="bob@example.com", password="x" * 12)
        self.client.force_login(self.user)

    def test_create_product_without_invoice_or_serial(self):
        response = self.client.post("/api/products/", json.dumps({"name": "Desk Lamp", "brand": "IKEA"}),
                                    content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        product = Product.objects.get(owner=self.user)
        self.assertEqual(product.name, "Desk Lamp")

    def test_identical_models_are_separate_products(self):
        Product.objects.create(owner=self.user, name="Mouse", brand="Logi", model="M331")
        Product.objects.create(owner=self.user, name="Mouse", brand="Logi", model="M331")
        self.assertEqual(Product.objects.filter(owner=self.user, name="Mouse").count(), 2)

    def test_multiple_identifiers_and_archive_preserves_record(self):
        product = Product.objects.create(owner=self.user, name="Phone")
        ProductIdentifier.objects.create(product=product, identifier_type="SERIAL", identifier_value="SN1")
        ProductIdentifier.objects.create(product=product, identifier_type="IMEI", identifier_value="123456789012345")
        self.assertEqual(product.identifiers.count(), 2)
        product.archive()
        product.refresh_from_db()
        self.assertTrue(product.is_archived)
        self.assertIsNotNone(product.archived_at)
        self.assertEqual(Product.objects.filter(pk=product.pk).count(), 1)

    def test_cross_user_detail_and_photo_404(self):
        product = Product.objects.create(owner=self.other, name="Secret")
        self.assertEqual(self.client.get(f"/api/products/{product.pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/products/{product.pk}/photo/").status_code, 404)

    def test_search_matches_serial_number(self):
        product = Product.objects.create(owner=self.user, name="Laptop")
        ProductIdentifier.objects.create(product=product, identifier_type="SERIAL", identifier_value="SN-9911")
        response = self.client.get("/api/products/", {"q": "SN-9911"})
        self.assertEqual([r["name"] for r in response.json()["results"]], ["Laptop"])

    def test_missing_photo_file_returns_404_not_500(self):
        product = Product.objects.create(owner=self.user, name="Ghost photo")
        product.image.name = "product_images/does-not-exist.png"  # DB points at a missing file
        product.save()
        response = self.client.get(f"/api/products/{product.pk}/photo/")
        self.assertEqual(response.status_code, 404)

    def test_health_score_full_and_bare(self):
        from datetime import timedelta

        from django.utils import timezone

        from purchases.models import Purchase, PurchaseItem
        from servicing.models import ServiceRecord
        from warranties.models import Warranty

        bare = Product.objects.create(owner=self.user, name="Bare")
        self.assertEqual(product_health(bare)["score"], 0)

        from catalog.models import ProductCategory

        full = Product.objects.create(
            owner=self.user, name="Full", category=ProductCategory.objects.first(),
            acquisition_date=timezone.localdate() - timedelta(days=30))
        full.image.save("x.jpg", __import__("django.core.files.base", fromlist=["ContentFile"]).ContentFile(b"x"), save=False)
        full.save()
        ProductIdentifier.objects.create(product=full, identifier_type="SERIAL", identifier_value="S1")
        purchase = Purchase.objects.create(owner=self.user, retailer_name="Shop")
        PurchaseItem.objects.create(purchase=purchase, product=full, description="Full")
        Warranty.objects.create(product=full, provider="Maker", end_date=timezone.localdate() + timedelta(days=300))
        ServiceRecord.objects.create(product=full, service_date=timezone.localdate(), service_type="REPAIR")
        health = product_health(full)
        self.assertEqual(health["score"], 100, health)
        self.assertEqual(health["missing"], [])

        # API detail exposes the breakdown for the ring UI
        data = self.client.get(f"/api/products/{full.pk}/").json()
        self.assertEqual(data["health"], 100)
        self.assertEqual(data["health_detail"]["missing"], [])

    def test_location_field_create_search_and_update(self):
        import json

        r = self.client.post("/api/products/", json.dumps({"name": "Drill", "location": "Garage shelf 2"}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["location"], "Garage shelf 2")
        found = self.client.get("/api/products/", {"q": "Garage shelf"}).json()["results"]
        self.assertEqual([p["name"] for p in found], ["Drill"])
        pid = r.json()["id"]
        moved = self.client.post(f"/api/products/{pid}/", json.dumps({"location": "Hall cupboard"}),
                                 content_type="application/json")
        self.assertEqual(moved.status_code, 200, moved.content)
        self.assertEqual(moved.json()["location"], "Hall cupboard")

    def test_lend_and_return_lifecycle(self):
        import json
        from datetime import timedelta

        from django.utils import timezone

        product = Product.objects.create(owner=self.user, name="Drill")
        r = self.client.post(f"/api/products/{product.pk}/lend/",
                             json.dumps({"to": "Rahul", "return_due": str(timezone.localdate() + timedelta(days=7))}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["is_lent"])
        # double-lend refused
        again = self.client.post(f"/api/products/{product.pk}/lend/", json.dumps({"to": "Sam"}),
                                 content_type="application/json")
        self.assertEqual(again.status_code, 400)
        # other user cannot lend/return it
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(f"/api/products/{product.pk}/return/", {},
                                          content_type="application/json").status_code, 404)
        self.client.force_login(self.user)
        back = self.client.post(f"/api/products/{product.pk}/return/", {}, content_type="application/json")
        self.assertEqual(back.status_code, 200)
        self.assertFalse(back.json()["is_lent"])

    def test_duplicate_detection_and_merge(self):
        import json

        from servicing.models import ServiceRecord
        from warranties.models import Warranty

        keep = Product.objects.create(owner=self.user, name="Camera A", brand="Canon")
        dupe = Product.objects.create(owner=self.user, name="Camera A copy", brand="Canon")
        ProductIdentifier.objects.create(product=keep, identifier_type="SERIAL", identifier_value="SN-DUP-1")
        ProductIdentifier.objects.create(product=dupe, identifier_type="SERIAL", identifier_value="SN-DUP-1")
        ProductIdentifier.objects.create(product=dupe, identifier_type="BARCODE", identifier_value="5901234123457")
        warranty = Warranty.objects.create(product=dupe, provider="Canon")
        ServiceRecord.objects.create(product=dupe, service_date="2026-01-01", service_type="REPAIR", provider="FixIt")

        groups = self.client.get("/api/products/duplicates/").json()["groups"]
        self.assertEqual(len(groups), 1)
        self.assertEqual({p["id"] for p in groups[0]["products"]}, {keep.pk, dupe.pk})

        r = self.client.post("/api/products/merge/", json.dumps({"source_id": dupe.pk, "target_id": keep.pk}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        keep.refresh_from_db(); dupe.refresh_from_db()
        self.assertTrue(dupe.is_archived)
        self.assertEqual({i.identifier_value for i in keep.identifiers.all()}, {"SN-DUP-1", "5901234123457"})
        self.assertEqual(keep.warranties.count(), 1)
        self.assertEqual(keep.service_records.count(), 1)
        # group resolved
        self.assertEqual(self.client.get("/api/products/duplicates/").json()["groups"], [])

        # cross-user merge refused
        foreign = Product.objects.create(owner=self.other, name="Foreign")
        r = self.client.post("/api/products/merge/", json.dumps({"source_id": foreign.pk, "target_id": keep.pk}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 404)

    def test_gallery_upload_set_main_and_delete(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        product = Product.objects.create(owner=self.user, name="GalleryCam")
        png = SimpleUploadedFile("plate.png", b"\x89PNG\r\n\x1a\n" + b"\0" * 64, content_type="image/png")
        r = self.client.post(f"/api/products/{product.pk}/photos/", {"photo": png, "caption": "Serial plate"})
        self.assertEqual(r.status_code, 201, r.content)
        photoid = r.json()["id"]
        detail = self.client.get(f"/api/products/{product.pk}/").json()
        self.assertEqual([p["caption"] for p in detail["photos"]], ["Serial plate"])

        served = self.client.get(f"/api/products/{product.pk}/photos/{photoid}/")
        self.assertEqual(served.status_code, 200)

        # make it the cover
        r = self.client.post(f"/api/products/{product.pk}/photos/{photoid}/main/", {}, content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        product.refresh_from_db()
        self.assertTrue(product.image.name.endswith(".png"))
        self.assertEqual(product.photos.count(), 0)  # promoted out of the gallery, no row left

        # second photo can be deleted; cross-user access is 404
        png2 = SimpleUploadedFile("back.png", b"\x89PNG\r\n\x1a\n" + b"\1" * 64, content_type="image/png")
        r = self.client.post(f"/api/products/{product.pk}/photos/", {"photo": png2})
        pid2 = r.json()["id"]
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(f"/api/products/{product.pk}/photos/{pid2}/").status_code, 404)
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(f"/api/products/{product.pk}/photos/{pid2}/delete/", {},
                                          content_type="application/json").status_code, 200)
        self.assertEqual(product.photos.count(), 0)

    def test_csv_import_creates_skips_duplicates_and_dry_run(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        csv_text = (
            "name,brand,model,category,location,serial\n"
            "Drill,Bosch,IXO,Garage,Garage shelf,DRILL-1\n"
            "Drill again,Bosch,IXO,Garage,Garage,DRILL-1\n"
            ",NoName,X,,,NONAME-1\n"
            "Hammer,,,,,HAM-9\n"
        )
        # dry run previews without creating
        up = SimpleUploadedFile("inv.csv", csv_text.encode(), content_type="text/csv")
        r = self.client.post("/api/products/import-csv/", {"file": up, "dry_run": "1"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["created_count"], 2)
        self.assertEqual(Product.objects.filter(owner=self.user, name="Drill").count(), 0)

        # real import: 2 created, duplicate + nameless skipped
        up = SimpleUploadedFile("inv.csv", csv_text.encode(), content_type="text/csv")
        r = self.client.post("/api/products/import-csv/", {"file": up})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["created_count"], 2)
        reasons = [s["reason"] for s in r.json()["skipped"]]
        self.assertIn("duplicate identifier", reasons)
        self.assertIn("missing name", reasons)
        drill = Product.objects.get(owner=self.user, name="Drill")
        self.assertEqual(drill.location, "Garage shelf")
        self.assertEqual(drill.identifiers.first().identifier_value, "DRILL-1")

    def test_custom_fields_lifecycle(self):
        import json as _json

        from catalog.models import CategoryField, ProductCategory

        from .models import ProductAttribute

        category = ProductCategory.objects.create(name="Watches")
        # non-staff cannot define fields
        r = self.client.post(f"/api/categories/{category.pk}/fields/",
                             _json.dumps({"name": "Movement", "field_type": "SELECT", "options": ["Automatic"]}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 403)
        # staff can
        self.user.is_staff = True
        self.user.save(update_fields=["is_staff"])
        r = self.client.post(f"/api/categories/{category.pk}/fields/",
                             _json.dumps({"name": "Movement", "field_type": "SELECT",
                                          "options": ["Automatic", "Quartz"], "required": True}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        movement_id = r.json()["id"]
        r = self.client.post(f"/api/categories/{category.pk}/fields/",
                             _json.dumps({"name": "Case size", "field_type": "NUMBER"}),
                             content_type="application/json")
        case_id = r.json()["id"]
        # duplicate field name rejected cleanly
        r = self.client.post(f"/api/categories/{category.pk}/fields/",
                             _json.dumps({"name": "Movement", "field_type": "TEXT"}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 400)

        # product created in the category
        r = self.client.post("/api/products/", _json.dumps({"name": "FieldWatch", "category_id": category.pk}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        product = Product.objects.get(owner=self.user, name="FieldWatch")
        self.assertEqual(product.category_id, category.pk)

        def patch(attrs):
            return self.client.post(f"/api/products/{product.pk}/",
                                    _json.dumps({"attributes": attrs}), content_type="application/json")

        # required field missing -> 400, and nothing persisted (atomic)
        r = patch([{"field_id": case_id, "value": "40"}])
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("required", r.json()["error"])
        self.assertEqual(ProductAttribute.objects.filter(product=product).count(), 0)

        # valid values persist typed
        r = patch([{"field_id": movement_id, "value": "Automatic"}, {"field_id": case_id, "value": "40.5"}])
        self.assertEqual(r.status_code, 200, r.content)
        detail = r.json()
        values = {a["field_id"]: a["value"] for a in detail["attributes"]}
        self.assertEqual(values[movement_id], "Automatic")
        self.assertEqual(float(values[case_id]), 40.5)

        # invalid number later in payload rolls back the earlier valid change
        r = patch([{"field_id": movement_id, "value": "Quartz"}, {"field_id": case_id, "value": "abc"}])
        self.assertEqual(r.status_code, 400, r.content)
        product.refresh_from_db()
        self.assertEqual(ProductAttribute.objects.get(product=product, field_id=movement_id).display_value, "Automatic")

        # invalid select option rejected
        r = patch([{"field_id": movement_id, "value": "Solar"}])
        self.assertEqual(r.status_code, 400)

        # attribute text is searchable
        hits = self.client.get("/api/products/?q=Automatic").json()["results"]
        self.assertIn(product.pk, [p["id"] for p in hits])

        # clearing an optional value removes the row
        r = patch([{"field_id": case_id, "value": ""}])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(ProductAttribute.objects.filter(product=product, field_id=case_id).exists())

        # switching category drops old-schema values
        other_cat = ProductCategory.objects.create(name="Cameras")
        r = self.client.post(f"/api/products/{product.pk}/", _json.dumps({"category_id": other_cat.pk}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["category_id"], other_cat.pk)
        self.assertEqual(ProductAttribute.objects.filter(product=product).count(), 0)
        # fields list for a category with none defined is empty, not an error
        self.assertEqual(self.client.get(f"/api/categories/{other_cat.pk}/fields/").json()["results"], [])
        self.assertEqual(CategoryField.objects.filter(category=other_cat).count(), 0)

    def test_identifier_add_and_duplicate_warning(self):
        p1 = Product.objects.create(owner=self.user, name="A")
        p2 = Product.objects.create(owner=self.user, name="B")
        r1 = self.client.post(f"/api/products/{p1.pk}/identifiers/",
                              json.dumps({"identifier_type": "SERIAL", "identifier_value": "DUP1"}),
                              content_type="application/json")
        self.assertEqual(r1.status_code, 201, r1.content)
        self.assertFalse(r1.json()["duplicate_warning"])
        r2 = self.client.post(f"/api/products/{p2.pk}/identifiers/",
                              json.dumps({"identifier_type": "SERIAL", "identifier_value": "DUP1"}),
                              content_type="application/json")
        self.assertTrue(r2.json()["duplicate_warning"])  # saved anyway, warned only
        self.assertEqual(p2.identifiers.count(), 1)
