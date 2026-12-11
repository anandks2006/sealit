from django.urls import path

from . import views

app_name = "ownership"

urlpatterns = [
    path("", views.ownership_list, name="list"),
    path("add/", views.ownership_create, name="create"),
    path("transfers/<int:pk>/accept/", views.transfer_accept, name="transfer_accept"),
    path("transfers/<int:pk>/reject/", views.transfer_reject, name="transfer_reject"),
    path("transfers/<int:pk>/cancel/", views.transfer_cancel, name="transfer_cancel"),
    path("product/<int:pk>/", views.ownership_product_timeline, name="timeline"),
]
