from django.urls import path

from . import views

app_name = "products"

urlpatterns = [
    path("", views.product_list, name="list"),
    path("add/", views.product_create, name="create"),
    path("<int:pk>/", views.product_detail, name="detail"),
    path("<int:pk>/claim-kit/", views.claim_kit, name="claim_kit"),
    path("<int:pk>/edit/", views.product_edit, name="edit"),
    path("<int:pk>/archive/", views.product_archive, name="archive"),
    path("<int:pk>/restore/", views.product_restore, name="restore"),
    path("<int:pk>/photo/", views.product_photo, name="photo"),
    path("<int:pk>/identifiers/add/", views.identifier_add, name="identifier_add"),
    path("<int:pk>/identifiers/<int:identifier_pk>/delete/", views.identifier_delete, name="identifier_delete"),
    path("<int:pk>/events/add/", views.event_add, name="event_add"),
]
