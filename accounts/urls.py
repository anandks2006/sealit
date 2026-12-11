from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("register/", views.register, name="register"),
    path("login/", views.SealitLoginView.as_view(), name="login"),
    path("google/login/", views.google_login, name="google_login"),
    path("google/callback/", views.google_callback, name="google_callback"),
    path("logout/", views.SealitLogoutView.as_view(), name="logout"),
    path(
        "password-reset/",
        auth_views.PasswordResetView.as_view(template_name="registration/password_reset.html"),
        name="password_reset",
    ),
    path(
        "password-reset/done/",
        auth_views.PasswordResetDoneView.as_view(template_name="registration/password_reset_done.html"),
        name="password_reset_done",
    ),
    path(
        "reset/<uidb64>/<token>/",
        auth_views.PasswordResetConfirmView.as_view(template_name="registration/password_reset_confirm.html"),
        name="password_reset_confirm",
    ),
    path(
        "reset/done/",
        auth_views.PasswordResetCompleteView.as_view(
            template_name="registration/password_reset_complete.html"
        ),
        name="password_reset_complete",
    ),
    path("settings/", views.profile, name="profile"),
    path("settings/avatar/", views.avatar, name="avatar"),
    path("settings/password/", views.SealitPasswordChangeView.as_view(), name="password_change"),
    path("settings/set-password/", views.set_password_view, name="set_password"),
    path("settings/export/", views.export_data, name="export"),
    path("settings/delete/", views.delete_account_page, name="delete_account_page"),
    path("settings/delete/confirm/", views.delete_account, name="delete_account"),
]
