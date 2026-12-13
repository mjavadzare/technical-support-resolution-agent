from rest_framework.views import exception_handler


def api_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        return None
    code = {
        400: "INVALID_ARGUMENT",
        401: "UNAUTHENTICATED",
        403: "NOT_FOUND_OR_FORBIDDEN",
        404: "NOT_FOUND_OR_FORBIDDEN",
    }.get(response.status_code, "REQUEST_FAILED")
    code = getattr(exc, "policy_code", code)
    response.data = {"error": {"code": code, "details": response.data}}
    return response
