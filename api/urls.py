from django.urls import path

from . import views

urlpatterns = [
    # auth
    path("session/", views.session),
    path("login/", views.login_view),
    path("logout/", views.logout_view),
    path("register/", views.register_view),
    path("password-reset/", views.password_reset_request),
    path("password-reset/confirm/", views.password_reset_confirm),
    # dashboard + products
    path("today/", views.today),
    path("products/", views.products),
    path("products/<int:pk>/", views.product_detail),
    path("products/<int:pk>/photo/", views.product_photo),
    path("products/<int:pk>/identifiers/", views.product_identifier_add),
    path("products/<int:pk>/archive/", views.product_archive),
    path("products/<int:pk>/restore/", views.product_archive, {"action": "restore"}),
    path("products/<int:pk>/passport/", views.passport_data),
    path("products/<int:pk>/passport.pdf", views.passport_pdf),
    path("products/<int:pk>/claim-kit.pdf", views.claim_kit_pdf),
    path("products/<int:pk>/resale-pack/", views.resale_pack),
    # purchases / warranties / service / ownership
    path("purchases/", views.purchases),
    path("purchases/<int:pk>/", views.purchase_detail),
    path("warranties/", views.warranties),
    path("service/", views.service_records),
    path("household/", views.household),
    path("household/<str:action>/", views.household_action),
    path("household/<str:action>/<int:pk>/", views.household_action),
    path("products/<int:pk>/maintenance/", views.maintenance),
    path("maintenance/<int:pk>/<str:action>/", views.maintenance_action),
    path("ownership/", views.ownership),
    path("ownership/transfers/<int:pk>/<str:action>/", views.ownership_transfer_respond),
    # evidence
    path("evidence/", views.evidence_list),
    path("evidence/<int:pk>/", views.evidence_detail),
    path("evidence/<int:pk>/files/<int:aid>/", views.evidence_file),
    path("evidence/<int:pk>/process/", views.evidence_process),
    path("evidence/<int:pk>/review/", views.evidence_review),
    # insurance snapshot (purchase-price basis)
    path("insurance-snapshot.pdf", views.insurance_snapshot_pdf),
    path("insurance-snapshot.csv", views.insurance_snapshot_csv),
    # sharing (manage + received) and public passport (token is the capability)
    path("sharing/", views.sharing),
    path("sharing/links/", views.sharing_create_link),
    path("sharing/links/<int:pk>/revoke/", views.sharing_revoke_link),
    path("sharing/shares/", views.sharing_create_share),
    path("sharing/shares/<int:pk>/revoke/", views.sharing_revoke_share),
    path("sharing/received/<int:pk>/", views.received_passport),
    path("public/passports/<str:token>/", views.public_passport),
    path("public/passports/<str:token>/unlock/", views.public_passport_unlock),
    path("public/passports/<str:token>/files/<int:aid>/", views.public_passport_file),
    path("public/passports/<str:token>/image/", views.public_passport_image),
    # gmail
    path("gmail/status/", views.gmail_status),
    path("gmail/app-config/", views.gmail_app_config_save),
    path("gmail/disconnect/", views.gmail_disconnect),
    path("gmail/messages/", views.gmail_messages),
    path("gmail/import/", views.gmail_import),
    # notifications + account
    path("notifications/", views.notifications),
    path("notifications/<int:pk>/read/", views.notification_mark_read),
    path("notifications/read-all/", views.notification_mark_all_read),
    path("profile/", views.profile),
    path("password-change/", views.password_change),
    path("set-password/", views.set_password),
    path("export/", views.export_data),
    path("delete-account/", views.delete_account),
]
