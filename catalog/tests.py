from django.test import TestCase

from .models import ProductCategory, seed_categories


class SeedTests(TestCase):
    def test_seed_is_idempotent(self):
        seed_categories()
        first = ProductCategory.objects.count()
        seed_categories()
        self.assertEqual(ProductCategory.objects.count(), first)
        self.assertGreaterEqual(first, 9)
        self.assertTrue(ProductCategory.objects.filter(name="Electronics").exists())

    def test_slug_generated(self):
        category = ProductCategory.objects.create(name="Home & Kitchen!")
        self.assertEqual(category.slug, "home-kitchen")
