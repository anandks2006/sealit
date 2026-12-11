from django.urls import path

from . import views

app_name = "integrations"

urlpatterns = [
    path("", views.gmail_status, name="status"),
    path("app-config/", views.gmail_app_config_save, name="app_config_save"),
    path("connect/", views.gmail_connect, name="connect"),
    path("callback/", views.gmail_callback, name="callback"),
    path("disconnect/", views.gmail_disconnect, name="disconnect"),
    path("messages/", views.gmail_messages, name="messages"),
    path("import/", views.gmail_import_selected, name="import_selected"),
]
