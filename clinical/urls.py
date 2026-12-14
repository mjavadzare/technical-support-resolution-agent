from django.urls import path

from clinical.api import ClinicalIdentityView, PacketCompleteView, PacketListView, PacketView

urlpatterns = [
    path("me/", ClinicalIdentityView.as_view()),
    path("packets/", PacketListView.as_view()),
    path("packets/<uuid:packet_id>/", PacketView.as_view()),
    path("packets/<uuid:packet_id>/complete/", PacketCompleteView.as_view()),
]
