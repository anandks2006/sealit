from django.db import models
from django.utils.text import slugify


INITIAL_CATEGORIES = [
    ("Electronics", "Electronics"),
    ("Computers and accessories", "Computers and accessories"),
    ("Mobile devices", "Mobile devices"),
    ("Home appliances", "Home appliances"),
    ("Furniture", "Furniture"),
    ("Vehicles and accessories", "Vehicles and accessories"),
    ("Tools and equipment", "Tools and equipment"),
    ("Clothing and accessories", "Clothing and accessories"),
    ("Other", "Other"),
]


class ProductCategory(models.Model):
    name = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=140, unique=True, blank=True)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "Product categories"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name) or "category"
        super().save(*args, **kwargs)


def seed_categories():
    """Idempotent seeding of the initial configurable category list (PRD 4.3)."""
    created = []
    for name, _ in INITIAL_CATEGORIES:
        _, was_created = ProductCategory.objects.get_or_create(name=name)
        if was_created:
            created.append(name)
    return created
