"""The local clinical server exposes no support simulator endpoints."""

from django.urls import include, path

from clinical.browser import workspace
from support.i18n import language_catalog

urlpatterns = [
    path("", workspace),
    path("api/clinical/v1/", include("clinical.urls")),
    path("api/i18n/<str:language>/", language_catalog),
]
