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
    path("admin/", admin.site.urls),
    path("api/", include("api.urls")),
    re_path(r"^app/(?P<path>.*)$", api_views.spa, name="spa"),
    path("", include("dashboard.urls")),
    path("accounts/", include("accounts.urls")),
    path("products/", include("products.urls")),
    path("purchases/", include("purchases.urls")),
    path("evidence/", include("evidence.urls")),
    path("warranties/", include("warranties.urls")),
    path("service/", include("servicing.urls")),
    path("ownership/", include("ownership.urls")),
    path("passports/", include("passports.urls")),
    path("sharing/", include("sharing.urls")),
    path("integrations/gmail/", include("integrations.urls")),
    path("notifications/", include("notifications.urls")),
]
