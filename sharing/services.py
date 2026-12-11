from passports.sections import SECTION_KEYS

from .models import ShareLink, hash_token


def clean_permissions(raw):
    return [s for s in (raw or []) if s in SECTION_KEYS]


def resolve_link(raw_token):
    """Look a link up by token HASH only; the raw token is never stored."""
    if not raw_token:
        return None
    return (
        ShareLink.objects.select_related("product")
        .filter(token_hash=hash_token(raw_token))
        .first()
    )
