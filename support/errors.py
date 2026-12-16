from rest_framework.views import exception_handler

from support.i18n import text


def translated_details(value):
    if isinstance(value, dict):
        return {key: translated_details(item) for key, item in value.items()}
    if isinstance(value, list):
        return [translated_details(item) for item in value]
    return text(str(value)) if isinstance(value, str) else value


def api_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        return None
    code = {
        400: "INVALID_ARGUMENT",
        401: "UNAUTHENTICATED",
        403: "NOT_FOUND_OR_FORBIDDEN",
        404: "NOT_FOUND_OR_FORBIDDEN",
        429: "RATE_LIMITED",
    }.get(response.status_code, "REQUEST_FAILED")
    code = getattr(exc, "policy_code", code)
    response.data = {"error": {"code": code, "details": translated_details(response.data)}}
    return response
