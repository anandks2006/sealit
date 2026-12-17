from django.urls import path

from . import views

app_name = "accounts"

# Only redirect/file endpoints remain here — the React app owns all auth UI
# (password flows go through /api/, Google sign-in redirects through these).
urlpatterns = [
    path("google/login/", views.google_login, name="google_login"),
    path("google/callback/", views.google_callback, name="google_callback"),
    path("settings/avatar/", views.avatar, name="avatar"),
]
