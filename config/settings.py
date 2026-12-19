"""Sealit settings.

Environment-driven. Development defaults are safe for local use only;
production deployments must set SECRET_KEY, DEBUG=0 and the secure flags.
"""
import os
import sys
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv():
    """Load KEY=VALUE pairs from BASE_DIR/.env (real env vars win)."""
    env_path = BASE_DIR / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


def env(name, default=""):
    return os.environ.get(name, default)


def env_bool(name, default=False):
    return env(name, "1" if default else "0").lower() in ("1", "true", "yes")


# Secure by default: DEBUG is OFF unless explicitly enabled (set DJANGO_DEBUG=1 for local dev).
DEBUG = env_bool("DJANGO_DEBUG", False)
_TESTING = "test" in sys.argv
SECRET_KEY = env("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if DEBUG or _TESTING:
        SECRET_KEY = "django-insecure-dev-only-change-me"
    else:
        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY is not set. Generate one with: "
            "python -c \"from django.core.management.utils import get_random_secret_key as g; print(g())\""
        )
ALLOWED_HOSTS = [
    h.strip()
    for h in env("DJANGO_ALLOWED_HOSTS", "*" if DEBUG else "localhost,127.0.0.1").split(",")
    if h.strip()
]
CSRF_TRUSTED_ORIGINS = [o.strip() for o in env("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Sealit modules (PRD section 6.2). The React SPA is the only frontend;
    # dashboard summaries are served by the api app (/api/today/).
    "accounts",
    "catalog",
    "products",
    "purchases",
    "evidence",
    "ocr_engine",
    "warranties",
    "servicing",
    "ownership",
    "passports",
    "sharing",
    "integrations",
    "notifications",
    "audit",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "api.middleware.TokenAuthMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "accounts.household.ActingAsMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],  # no server-rendered templates: React SPA only (admin uses its own)
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "notifications.context_processors.unread_count",
            ],
        },
    },
]

# SQLite for initial development; set DATABASE_URL=postgresql://user:pass@host:5432/dbname
# (needs requirements-postgres.txt) to run on PostgreSQL with no code changes (PRD 6.6).
def _database_from_url(url):
    from urllib.parse import unquote, urlparse

    parsed = urlparse(url)
    if parsed.scheme in ("postgres", "postgresql"):
        return {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": parsed.path.lstrip("/") or "",
            "USER": unquote(parsed.username or ""),
            "PASSWORD": unquote(parsed.password or ""),
            "HOST": parsed.hostname or "",
            "PORT": str(parsed.port or ""),
        }
    if parsed.scheme == "sqlite":
        # sqlite:///rel.db -> relative; sqlite:////abs/path.db -> absolute (strip exactly one slash).
        name = parsed.path[1:] if parsed.path.startswith("/") else parsed.path
        name = name or "db.sqlite3"
        return {"ENGINE": "django.db.backends.sqlite3", "NAME": name}
    raise ValueError(f"Unsupported DATABASE_URL scheme: {parsed.scheme!r}")


_database_url = env("DATABASE_URL", "")
DATABASES = {
    "default": _database_from_url(_database_url)
    if _database_url
    else {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}
}

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "dashboard:home"
LOGOUT_REDIRECT_URL = "accounts:login"

LANGUAGE_CODE = "en-us"
TIME_ZONE = env("DJANGO_TIME_ZONE", "UTC")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# Private document storage: outside any public URL space (PRD 5.8, 7.3).
PRIVATE_MEDIA_ROOT = Path(env("SEALIT_PRIVATE_ROOT", str(BASE_DIR / "private_media")))
MEDIA_ROOT = PRIVATE_MEDIA_ROOT
MEDIA_URL = "/private-media/"  # never served directly; views mediate access

# Upload limits (PRD 4.5.1: configurable)
SEALIT_MAX_UPLOAD_BYTES = int(env("SEALIT_MAX_UPLOAD_BYTES", str(10 * 1024 * 1024)))
SEALIT_ALLOWED_EXTENSIONS = [".pdf", ".jpg", ".jpeg", ".png", ".webp", ".txt"]

# Minutes before a stuck PROCESSING evidence item is reclaimed by the worker.
SEALIT_STALE_PROCESSING_MINUTES = int(env("SEALIT_STALE_PROCESSING_MINUTES", "15"))

# Optional self-hosted malware scanner command (PRD 7.3), e.g. "clamscan --no-summary".
SEALIT_MALWARE_SCANNER_CMD = env("SEALIT_MALWARE_SCANNER_CMD", "")

# OCR (PRD 4.6): primary PaddleOCR, secondary Tesseract. Both optional at runtime.
# When on, the web process only queues evidence; `process_evidence_queue --watch`
# (the compose "worker" service) does the OCR so requests never block for ~20 s.
SEALIT_OCR_ASYNC = env_bool("SEALIT_OCR_ASYNC", False)
SEALIT_OCR_PRIMARY = env("SEALIT_OCR_ENGINE", "paddle")  # paddle | tesseract | ocria-nano | auto
SEALIT_TESSERACT_CMD = env("SEALIT_TESSERACT_CMD", "")

# Gmail OAuth (PRD 4.14): unset = integration shown as "not configured", core unaffected.
GOOGLE_CLIENT_ID = env("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = env("GOOGLE_CLIENT_SECRET", "")
# Fernet key for stored OAuth credentials. In production set SEALIT_TOKEN_KEY explicitly.
SEALIT_TOKEN_KEY = env("SEALIT_TOKEN_KEY", "")

# Web Push (VAPID) for browser notifications. Unset = push disabled.
SEALIT_VAPID_PUBLIC_KEY = env("SEALIT_VAPID_PUBLIC_KEY", "")
SEALIT_VAPID_PRIVATE_KEY = env("SEALIT_VAPID_PRIVATE_KEY", "")
SEALIT_VAPID_SUBJECT = env("SEALIT_VAPID_SUBJECT", "mailto:sealit@localhost")

# Reminder email: set EMAIL_HOST (+ credentials) to really deliver; unset = printed to the console.
EMAIL_HOST = env("EMAIL_HOST", "")
EMAIL_PORT = int(env("EMAIL_PORT", "587"))
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
EMAIL_TIMEOUT = 15
EMAIL_BACKEND = env("DJANGO_EMAIL_BACKEND", "django.core.mail.backends.smtp.EmailBackend" if EMAIL_HOST else "django.core.mail.backends.console.EmailBackend")
SEALIT_BASE_URL = env("SEALIT_BASE_URL", "")  # e.g. https://sealit.example.com, used for links in emails
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "Sealit <no-reply@sealit.local>")

# Session / security hardening (PRD 7.1). Secure cookies recommended in production HTTPS.
SESSION_COOKIE_HTTPONLY = True
# Secure cookies are on whenever DEBUG is off (production is HTTPS). To trial a
# production build over plain http://, set DJANGO_SESSION_SECURE=0 DJANGO_CSRF_SECURE=0.
SESSION_COOKIE_SECURE = env_bool("DJANGO_SESSION_SECURE", not DEBUG)
CSRF_COOKIE_SECURE = env_bool("DJANGO_CSRF_SECURE", not DEBUG)
SECURE_SSL_REDIRECT = env_bool("DJANGO_SSL_REDIRECT", False)
if env_bool("DJANGO_BEHIND_PROXY", False):  # TLS terminated by nginx/Caddy/a load balancer
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_HSTS_SECONDS = int(env("DJANGO_HSTS_SECONDS", "0"))  # e.g. 31536000 once HTTPS is verified
SECURE_CONTENT_TYPE_NOSNIFF = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = int(env("DJANGO_SESSION_AGE", str(60 * 60 * 24 * 14)))
SESSION_SAVE_EVERY_REQUEST = False

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": env("DJANGO_LOG_LEVEL", "INFO")},
}
