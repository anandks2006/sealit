from django.urls import path

from . import views

app_name = "passports"

urlpatterns = [
    path("<int:pk>/", views.passport_page, name="page"),
    path("<int:pk>/pdf/", views.passport_pdf, name="pdf"),
]
