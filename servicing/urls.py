from django.urls import path

from . import views

app_name = "servicing"

urlpatterns = [
    path("", views.service_list, name="list"),
    path("add/", views.service_create, name="create"),
    path("<int:pk>/edit/", views.service_edit, name="edit"),
    path("<int:pk>/delete/", views.service_delete, name="delete"),
]
