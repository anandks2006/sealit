from django.urls import path

from . import views

app_name = "integrations"

# Redirect-only endpoints; the Gmail UI and message import live in the
# React app via /api/gmail/*.
urlpatterns = [
    path("connect/", views.gmail_connect, name="connect"),
    path("callback/", views.gmail_callback, name="callback"),
]
