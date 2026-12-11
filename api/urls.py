from django.urls import path

from . import views

urlpatterns = [
    path("session/", views.session),
    path("login/", views.login_view),
    path("logout/", views.logout_view),
    path("today/", views.today),
    path("products/", views.products),
    path("products/<int:pk>/", views.product_detail),
    path("warranties/", views.warranties),
]
