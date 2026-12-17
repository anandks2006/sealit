"""Account endpoints that don't render HTML: Google sign-in (redirect flow)
and own-avatar file serving. All account UI lives in the React app and
talks to /api/ (see api.views)."""
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import redirect
from django.urls import reverse

from audit.services import log_action

GOOGLE_LOGIN_REDIRECT_NAME = "accounts:google_callback"


def google_login(request):
    """"Sign in with Google" — redirects to Google's account chooser."""
    from integrations.gmail_service import GmailNotConfigured, build_login_url

    if request.user.is_authenticated:
        return redirect("/")
    redirect_uri = request.build_absolute_uri(reverse(GOOGLE_LOGIN_REDIRECT_NAME))
    try:
        url, state = build_login_url(redirect_uri)
    except GmailNotConfigured:
        messages.error(
            request,
            "Google sign-in is not configured yet. A staff user can add the Google "
            "app credentials on the Gmail settings page.",
        )
        return redirect("/")
    request.session["google_login_state"] = state
    request.session["google_login_redirect_uri"] = redirect_uri
    if request.GET.get("next"):
        request.session["google_login_next"] = request.GET["next"]
    return redirect(url)


def google_callback(request):
    """"Google choice made — verify claims, find-or-create the Sealit user by
    their verified Google email, and log them in."""
    from django.contrib.auth import login as auth_login

    from integrations.gmail_service import GmailNotConfigured, exchange_login_code

    User = get_user_model()
    redirect_uri = request.session.pop(
        "google_login_redirect_uri", request.build_absolute_uri(reverse(GOOGLE_LOGIN_REDIRECT_NAME))
    )
    expected_state = request.session.pop("google_login_state", "")
    next_url = request.session.pop("google_login_next", "") or "/"
    if expected_state and request.GET.get("state", "") != expected_state:
        messages.error(request, "Google sign-in could not be verified. Please try again.")
        return redirect("/")
    code = request.GET.get("code", "")
    if not code:
        messages.error(request, "Google did not return an authorisation code. Sign-in was cancelled.")
        return redirect("/")
    try:
        claims = exchange_login_code(code, redirect_uri, state=expected_state or None)
    except GmailNotConfigured:
        messages.error(request, "Google sign-in is not configured on this server.")
        return redirect("/")
    except Exception:
        messages.error(request, "Google sign-in failed. Please try again.")
        return redirect("/")

    email = (claims.get("email") or "").strip().lower()
    if not email or not claims.get("email_verified"):
        messages.error(request, "Google did not return a verified email address, so sign-in was refused.")
        return redirect("/")

    user = User.objects.filter(email__iexact=email).first()
    if user is None:
        user = User.objects.create_user(
            email=email, password=None, display_name=claims.get("name", "")[:150]
        )
        log_action(user, "auth.google_register")
    elif not user.display_name and claims.get("name"):
        user.display_name = claims["name"][:150]
        user.save(update_fields=["display_name", "updated_at"])
    if not user.is_active:
        messages.error(request, "This account is deactivated. Contact the administrator.")
        return redirect("/")
    auth_login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    log_action(user, "auth.google_login")
    messages.success(request, f"Signed in with Google as {email}.")
    return redirect(next_url)


@login_required
def avatar(request):
    """Serve the signed-in user's own profile photo (private storage)."""
    if not request.user.profile_photo:
        raise Http404("No profile photograph set.")
    try:
        return FileResponse(request.user.profile_photo.open("rb"), as_attachment=False)
    except (FileNotFoundError, OSError):
        raise Http404("Profile photograph file is missing.")
