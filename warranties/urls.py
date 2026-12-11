from django.urls import path

from . import views

app_name = "warranties"

urlpatterns = [
    path("", views.warranty_list, name="list"),
    path("add/", views.warranty_create, name="create"),
    path("<int:pk>/", views.warranty_detail, name="detail"),
    path("<int:pk>/edit/", views.warranty_edit, name="edit"),
    path("<int:pk>/claims/add/", views.claim_create, name="claim_create"),
    path("<int:pk>/claims/<int:claim_pk>/edit/", views.claim_edit, name="claim_edit"),
]
