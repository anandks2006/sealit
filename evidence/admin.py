from django.contrib import admin

from .models import EvidenceAssociation, EvidenceAttachment, EvidenceExtraction, EvidenceItem


@admin.register(EvidenceItem)
class EvidenceItemAdmin(admin.ModelAdmin):
    list_display = ("title", "owner", "evidence_type", "processing_status", "created_at")
    list_filter = ("processing_status", "source_type", "evidence_type")


admin.site.register(EvidenceAttachment)
admin.site.register(EvidenceExtraction)
admin.site.register(EvidenceAssociation)
