from django.contrib import admin
from django.db import connection
from django.http import FileResponse, JsonResponse
from django.urls import include, path, re_path

from api import views as api_views


def health_check(request):
    """Unauthenticated liveness/readiness probe for monitors & deploys."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        db_ok = True
    except Exception:
        db_ok = False
    return JsonResponse(
        {"status": "ok" if db_ok else "degraded", "database": db_ok}, status=200 if db_ok else 503
    )


def service_worker(request):
    """Serve the PWA service worker from the site root (scope requirement)."""
    from pathlib import Path

    from django.conf import settings as dj_settings

    sw_path = Path(dj_settings.BASE_DIR) / "static" / "sw.js"
    response = FileResponse(open(sw_path, "rb"), content_type="application/javascript")
    response["Cache-Control"] = "no-cache"
    return response


urlpatterns = [
    path("health/", health_check, name="health"),
    path("sw.js", service_worker, name="service_worker"),
    path("calendar/<str:token>.ics", api_views.calendar_feed),
    path("admin/", admin.site.urls),
    path("api/", include("api.urls")),
    # Redirect-only OAuth endpoints (no HTML): Google sign-in + Gmail connect.
    path("accounts/", include("accounts.urls")),
    path("integrations/gmail/", include("integrations.urls")),
    # Everything else is the React SPA (client-side routing).
    re_path(r"^.*$", api_views.spa, name="spa"),
]
