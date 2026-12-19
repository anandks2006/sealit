"""Bearer API-token authentication for programmatic clients (extension,
scripts). Runs its process_view hook BEFORE CsrfViewMiddleware (list order)
so a valid token both sets request.user and exempts the request from CSRF
(token possession is the credential; session-cookie CSRF doesn't apply).
Invalid tokens get an immediate 401.
"""
import hashlib

from django.http import JsonResponse
from django.utils import timezone


class TokenAuthMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        header = request.META.get("HTTP_AUTHORIZATION", "")
        if not header.startswith("Bearer "):
            return None
        from accounts.models import ApiToken

        raw = header[7:].strip()
        token = (
            ApiToken.objects.select_related("user")
            .filter(token_hash=hashlib.sha256(raw.encode("utf-8")).hexdigest())
            .first()
        )
        if token is None or not token.user.is_active:
            return JsonResponse({"error": "Invalid API token."}, status=401)
        request.user = token.user
        request._sealit_token_auth = True
        token.last_used_at = timezone.now()
        token.save(update_fields=["last_used_at"])
        view_func.csrf_exempt = True  # skip CSRF for bearer-authenticated calls
        return None
