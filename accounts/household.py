"""Household access: a member can 'act as' an owner who accepted them.

Implemented as a request-level switch (session["acting_as"]) so every existing
`owner=request.user` query keeps working unchanged. While acting, only the
ALLOWED API areas are reachable; account, export, Gmail, sharing, notifications,
ownership transfers and resale links are not."""
from django.http import JsonResponse

ALLOWED = ("today/", "products/", "purchases/", "warranties/", "claims/", "service/", "evidence/", "maintenance/", "search/", "reports/",
           "household/", "session/", "logout/")
DENIED = ("/resale-pack/",)


class ActingAsMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.real_user = request.user
        request.acting_as = None
        if request.path.startswith("/api/") and request.user.is_authenticated:
            owner_id = request.session.get("acting_as")
            if owner_id:
                from .models import HouseholdMember

                link = HouseholdMember.objects.filter(
                    owner_id=owner_id, member=request.user, status="ACTIVE").select_related("owner").first()
                if link is None:
                    request.session.pop("acting_as", None)
                else:
                    sub = request.path[len("/api/"):]
                    if not sub.startswith(ALLOWED) or any(d in request.path for d in DENIED):
                        return JsonResponse({"error": "Not available while viewing a shared household."}, status=403)
                    link.owner._acting_member = request.real_user.email  # recorded in the audit log
                    request.acting_as = link.owner
                    request.user = link.owner
        return self.get_response(request)
