from django.urls import path

from . import views

app_name = "evidence"

urlpatterns = [
    path("", views.evidence_list, name="list"),
    path("add/", views.evidence_create, name="create"),
    path("camera/", views.evidence_camera, name="camera"),
    path("<int:pk>/", views.evidence_detail, name="detail"),
    path("<int:pk>/process/", views.evidence_process, name="process"),
    path("<int:pk>/review/", views.evidence_review, name="review"),
    path("<int:pk>/classify/", views.evidence_classify, name="classify"),
    path("<int:pk>/associate/", views.evidence_associate, name="associate"),
    path("<int:pk>/associations/<int:association_pk>/remove/", views.evidence_unassociate, name="unassociate"),
    path("<int:pk>/files/<int:attachment_pk>/", views.evidence_download, name="download"),
    path("<int:pk>/delete/", views.evidence_delete, name="delete"),
]
