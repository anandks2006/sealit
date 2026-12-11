"""At-rest encryption for OAuth credentials (PRD 7.4).

SEALIT_TOKEN_KEY (a Fernet key) should be set in production. For local
development a key is derived from SECRET_KEY so the app runs out of the
box — documented in SECURITY.md as dev-only.
"""
import base64
import hashlib
import json

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


def _fernet():
    key = getattr(settings, "SEALIT_TOKEN_KEY", "")
    if not key:
        digest = hashlib.sha256(settings.SECRET_KEY.encode("utf-8")).digest()
        key = base64.urlsafe_b64encode(digest).decode()
    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt_credentials(payload: dict) -> str:
    return _fernet().encrypt(json.dumps(payload).encode("utf-8")).decode("utf-8")


def decrypt_credentials(token: str) -> dict:
    if not token:
        return {}
    try:
        return json.loads(_fernet().decrypt(token.encode("utf-8")))
    except (InvalidToken, ValueError):
        return {}


def encrypt_text(value: str) -> str:
    return _fernet().encrypt((value or "").encode("utf-8")).decode("utf-8")


def decrypt_text(token: str) -> str:
    if not token:
        return ""
    try:
        return _fernet().decrypt(token.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError):
        return ""
