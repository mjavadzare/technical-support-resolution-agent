"""Configurable DRF rate throttles with dynamic settings lookup and brute-force protection."""

import re

from django.conf import settings
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle

THROTTLE_RATE_RE = re.compile(r"^[1-9][0-9]*/(s|sec|second|m|min|minute|h|hour|d|day)$")


def valid_throttle_rate(rate: object) -> bool:
    """Return True when rate is a positive DRF rate literal (e.g. '60/minute')."""
    return isinstance(rate, str) and bool(THROTTLE_RATE_RE.fullmatch(rate))


class DynamicAnonRateThrottle(AnonRateThrottle):
    """Throttle unauthenticated requests using settings.API_THROTTLE_ANON_RATE."""

    def get_rate(self):
        return getattr(settings, "API_THROTTLE_ANON_RATE", None) or None


class DynamicUserRateThrottle(UserRateThrottle):
    """Throttle authenticated users using settings.API_THROTTLE_USER_RATE."""

    def get_rate(self):
        return getattr(settings, "API_THROTTLE_USER_RATE", None) or None

    def get_cache_key(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return None
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


class ThrottledAPIViewMixin:
    """Enforce DRF throttling before permission denial and on invalid-token failures.

    DRF's default APIView.initial runs check_permissions before check_throttles, which lets
    unauthenticated or invalid-token floods receive 401 indefinitely without triggering
    AnonRateThrottle. Running check_throttles on AuthenticationFailed and before permissions
    ensures both anonymous and brute-force token probes are rate-limited.
    """

    def initial(self, request, *args, **kwargs):
        self.format_kwarg = self.get_format_suffix(**kwargs)
        neg = self.perform_content_negotiation(request)
        request.accepted_renderer, request.accepted_media_type = neg
        version, scheme = self.determine_version(request, *args, **kwargs)
        request.version, request.versioning_scheme = version, scheme
        try:
            self.perform_authentication(request)
        except AuthenticationFailed:
            self.check_throttles(request)
            raise
        self.check_throttles(request)
        self.check_permissions(request)
