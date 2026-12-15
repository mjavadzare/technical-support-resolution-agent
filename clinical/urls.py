from django.urls import path

from clinical.api import (
    ClinicalIdentityView,
    ExtractionView,
    PacketCompleteView,
    PacketDownloadView,
    PacketExportView,
    PacketListView,
    PacketRevisionView,
    PacketView,
    SourceReviewView,
    TraceableImportView,
)

urlpatterns = [
    path("downloads/<uuid:artifact_id>/", PacketDownloadView.as_view()),
    path("me/", ClinicalIdentityView.as_view()),
    path("packets/", PacketListView.as_view()),
    path("workflows/", TraceableImportView.as_view()),
    path("packets/<uuid:packet_id>/", PacketView.as_view()),
    path("packets/<uuid:packet_id>/complete/", PacketCompleteView.as_view()),
    path("packets/<uuid:packet_id>/revisions/", PacketRevisionView.as_view()),
    path("packets/<uuid:packet_id>/source-review/", SourceReviewView.as_view()),
    path("packets/<uuid:packet_id>/extractions/", ExtractionView.as_view()),
    path("packets/<uuid:packet_id>/export/", PacketExportView.as_view()),
]
