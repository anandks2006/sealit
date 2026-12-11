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
    path("evidence/", views.evidence_list),
    path("evidence/<int:pk>/", views.evidence_detail),
    path("evidence/<int:pk>/process/", views.evidence_process),
    path("evidence/<int:pk>/review/", views.evidence_review),
]
