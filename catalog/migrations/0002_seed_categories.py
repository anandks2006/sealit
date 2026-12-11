from django.db import migrations
from django.utils.text import slugify

CATEGORIES = [
    "Electronics",
    "Computers and accessories",
    "Mobile devices",
    "Home appliances",
    "Furniture",
    "Vehicles and accessories",
    "Tools and equipment",
    "Clothing and accessories",
    "Other",
]


def seed(apps, schema_editor):
    ProductCategory = apps.get_model("catalog", "ProductCategory")
    for name in CATEGORIES:
        ProductCategory.objects.get_or_create(name=name, defaults={"slug": slugify(name)})


def unseed(apps, schema_editor):
    ProductCategory = apps.get_model("catalog", "ProductCategory")
    ProductCategory.objects.filter(name__in=CATEGORIES).delete()


class Migration(migrations.Migration):
    dependencies = [("catalog", "0001_initial")]
    operations = [migrations.RunPython(seed, unseed)]
