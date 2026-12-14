from django.conf import settings
from django.http import Http404, HttpResponseNotFound
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from support.i18n import catalog


class LoopbackOnlyMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.META.get("REMOTE_ADDR") not in {"127.0.0.1", "::1"}:
            return HttpResponseNotFound()
        return self.get_response(request)


@require_safe
@never_cache
def workspace(request):
    if not getattr(settings, "CLINICAL_SANDBOX_ENABLED", False):
        raise Http404
    response = render(
        request,
        "clinical/workspace.html",
        {
            "locale_catalog": catalog(request.LANGUAGE_CODE),
        },
    )
    response["Content-Security-Policy"] = (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "img-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )
    response["X-Frame-Options"] = "DENY"
    response["X-Content-Type-Options"] = "nosniff"
    response["Referrer-Policy"] = "no-referrer"
    return response
