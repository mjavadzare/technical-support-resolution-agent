from django.urls import path

from support.health import live, ready

urlpatterns = [
    path("health/live/", live),
    path("health/ready/", ready),
]
