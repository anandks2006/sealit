from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, PasswordChangeView, LogoutView
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.views.decorators.http import require_POST

from audit.services import log_action

from .forms import DeleteAccountForm, ProfileForm, RegisterForm

GOOGLE_LOGIN_REDIRECT_NAME = "accounts:google_callback"


def google_login(request):
    """"Sign in with Google" — redirects to Google's account chooser."""
    from django.urls import reverse

    from integrations.gmail_service import GmailNotConfigured, build_login_url

    if request.user.is_authenticated:
        return redirect("dashboard:home")
    redirect_uri = request.build_absolute_uri(reverse(GOOGLE_LOGIN_REDIRECT_NAME))
    try:
        url, state = build_login_url(redirect_uri)
    except GmailNotConfigured:
        messages.error(
            request,
            "Google sign-in is not configured yet. A staff user can add the Google "
            "app credentials on the Gmail settings page.",
        )
        return redirect("accounts:login")
    request.session["google_login_state"] = state
    request.session["google_login_redirect_uri"] = redirect_uri
    if request.GET.get("next"):
        request.session["google_login_next"] = request.GET["next"]
    return redirect(url)


def google_callback(request):
    """"Google choice made — verify claims, find-or-create the Sealit user by
    their verified Google email, and log them in."""
    from django.contrib.auth import get_user_model, login as auth_login
    from django.urls import reverse

    from integrations.gmail_service import GmailNotConfigured, exchange_login_code

    User = get_user_model()
    redirect_uri = request.session.pop(
        "google_login_redirect_uri", request.build_absolute_uri(reverse(GOOGLE_LOGIN_REDIRECT_NAME))
    )
    expected_state = request.session.pop("google_login_state", "")
    next_url = request.session.pop("google_login_next", "") or reverse("dashboard:home")
    if expected_state and request.GET.get("state", "") != expected_state:
        messages.error(request, "Google sign-in could not be verified. Please try again.")
        return redirect("accounts:login")
    code = request.GET.get("code", "")
    if not code:
        messages.error(request, "Google did not return an authorisation code. Sign-in was cancelled.")
        return redirect("accounts:login")
    try:
        claims = exchange_login_code(code, redirect_uri, state=expected_state or None)
    except GmailNotConfigured:
        messages.error(request, "Google sign-in is not configured on this server.")
        return redirect("accounts:login")
    except Exception:
        messages.error(request, "Google sign-in failed. Please try again.")
        return redirect("accounts:login")

    email = (claims.get("email") or "").strip().lower()
    if not email or not claims.get("email_verified"):
        messages.error(request, "Google did not return a verified email address, so sign-in was refused.")
        return redirect("accounts:login")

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
        return redirect("accounts:login")
    auth_login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    log_action(user, "auth.google_login")
    messages.success(request, f"Signed in with Google as {email}.")
    return redirect(next_url)


class SealitLoginView(LoginView):
    template_name = "registration/login.html"

    # Failed-attempt throttling (cache-backed; 5 failures → 15 min lockout
    # per email+IP). Keeps credential-stuffing cheap to stop without a new
    # dependency; swap the cache backend for Redis in multi-host deploys.
    MAX_FAILED = 5
    LOCKOUT_SECONDS = 15 * 60

    def _throttle_key(self, username=""):
        ip = self.request.META.get("REMOTE_ADDR", "unknown")
        return f"login-fail:{ip}:{username.strip().lower()}"

    def _is_locked(self, username):
        from django.core.cache import cache

        return cache.get(self._throttle_key(username), 0) >= self.MAX_FAILED

    def _record_failure(self, username):
        from django.core.cache import cache

        key = self._throttle_key(username)
        cache.set(key, cache.get(key, 0) + 1, self.LOCKOUT_SECONDS)

    def form_valid(self, form):
        username = form.cleaned_data.get("username", "")
        if self._is_locked(username):
            form.add_error(None, "Too many failed sign-in attempts. Please wait 15 minutes and try again.")
            return self.form_invalid(form, _already_counted=True)
        from django.core.cache import cache

        cache.delete(self._throttle_key(username))
        log_action(form.get_user(), "auth.login")
        return super().form_valid(form)

    def form_invalid(self, form, _already_counted=False):
        if not _already_counted:
            username = form.data.get("username", "")
            self._record_failure(username)
            log_action(None, "auth.login_failed", metadata={"ip": self.request.META.get("REMOTE_ADDR", "")})
            if self._is_locked(username):
                form.add_error(None, "Too many failed sign-in attempts. Please wait 15 minutes and try again.")
        return super().form_invalid(form)


class SealitLogoutView(LogoutView):
    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            log_action(request.user, "auth.logout")
        return super().dispatch(request, *args, **kwargs)


class SealitPasswordChangeView(PasswordChangeView):
    template_name = "registration/password_change.html"
    success_url = reverse_lazy("accounts:profile")

    def form_valid(self, form):
        log_action(self.request.user, "auth.password_change")
        messages.success(self.request, "Your password has been changed.")
        return super().form_valid(form)


def register(request):
    if request.user.is_authenticated:
        return redirect("dashboard:home")
    if request.method == "POST":
        form = RegisterForm(request.POST)
        if form.is_valid():
            user = form.save()
            log_action(user, "auth.register")
            login(request, user)
            messages.success(request, "Welcome to Sealit. Add your first product to get started.")
            return redirect("dashboard:home")
    else:
        form = RegisterForm()
    return render(request, "registration/register.html", {"form": form})


@login_required
def avatar(request):
    """Serve the signed-in user's own profile photo (private storage)."""
    from django.http import FileResponse, Http404

    if not request.user.profile_photo:
        raise Http404("No profile photograph set.")
    try:
        return FileResponse(request.user.profile_photo.open("rb"), as_attachment=False)
    except (FileNotFoundError, OSError):
        raise Http404("Profile photograph file is missing.")


@login_required
def set_password_view(request):
    """Let passwordless accounts (created via Sign in with Google) set a
    Sealit password, so they can also sign in with email + password."""
    from django.contrib.auth.forms import SetPasswordForm
    from django.contrib.auth import update_session_auth_hash

    if request.method == "POST":
        form = SetPasswordForm(request.user, request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)
            log_action(request.user, "auth.password_set")
            messages.success(request, "Password set. You can now also sign in with email and password.")
            return redirect("accounts:profile")
    else:
        form = SetPasswordForm(request.user)
    return render(request, "registration/set_password.html", {"form": form})


@login_required
def profile(request):
    if request.method == "POST":
        form = ProfileForm(request.POST, request.FILES, instance=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, "Profile updated.")
            return redirect("accounts:profile")
    else:
        form = ProfileForm(instance=request.user)
    return render(request, "accounts/settings.html", {"form": form})


@login_required
@require_POST
def delete_account(request):
    form = DeleteAccountForm(request.POST)
    if not form.is_valid():
        return render(request, "accounts/delete_account.html", {"form": form})
    user = request.user
    log_action(user, "account.delete_requested")
    # Remove private files before the cascade so nothing is orphaned on disk.
    from evidence.models import EvidenceAttachment

    for attachment in EvidenceAttachment.objects.filter(evidence_item__owner=user):
        try:
            attachment.original_file.delete(save=False)
        except Exception:
            pass
    if user.profile_photo:
        try:
            user.profile_photo.delete(save=False)
        except Exception:
            pass
    user.delete()  # cascades products, purchases, evidence, shares, tokens are none
    messages.success(request, "Your account and data have been deleted.")
    return redirect("accounts:register")


@login_required
def delete_account_page(request):
    return render(request, "accounts/delete_account.html", {"form": DeleteAccountForm()})


@login_required
def export_data(request):
    """ZIP/JSON export of the user's records (PRD 4.1 AUTH-07, 9.2). Implemented in Phase 9."""
    from .export_service import build_export_zip

    log_action(request.user, "account.export")
    return build_export_zip(request.user)
