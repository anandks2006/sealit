from django.urls import path

from . import views

app_name = "sharing"

urlpatterns = [
    path("", views.manage_sharing, name="manage"),
    path("links/<int:pk>/revoke/", views.revoke_link, name="revoke_link"),
    path("shares/<int:pk>/revoke/", views.revoke_share, name="revoke_share"),
    path("shared-with-me/<int:pk>/", views.recipient_passport, name="recipient_passport"),
    path("shared-with-me/<int:pk>/files/<int:attachment_pk>/", views.recipient_file, name="recipient_file"),
    path("shared-with-me/<int:pk>/image/", views.recipient_image, name="recipient_image"),
    path("link/<str:token>/", views.public_link, name="public_link"),
    path("link/<str:token>/files/<int:attachment_pk>/", views.public_link_file, name="public_link_file"),
    path("link/<str:token>/image/", views.public_link_image, name="public_link_image"),
]
