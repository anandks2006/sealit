"""Private media storage shared by accounts/products/evidence (PRD 5.8, 7.3).

Files live under PRIVATE_MEDIA_ROOT, which is outside any public static or
media URL space. They are only ever served through ownership-checked views.
"""
from django.conf import settings
from django.core.files.storage import FileSystemStorage


def private_storage():
    return FileSystemStorage(location=str(settings.PRIVATE_MEDIA_ROOT), base_url=None)


import uuid
from pathlib import Path


def _uuid_name(prefix, filename):
    ext = Path(filename).suffix.lower()
    return f"{prefix}/{uuid.uuid4().hex}{ext}"


# Module-level callables so migrations can serialize them.
def profile_photo_upload_to(instance, filename):
    return _uuid_name("profile_photos", filename)


def product_image_upload_to(instance, filename):
    return _uuid_name("product_images", filename)


def evidence_upload_to(instance, filename):
    return _uuid_name("evidence", filename)
