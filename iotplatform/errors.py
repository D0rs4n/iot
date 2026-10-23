"""One error format for the whole API:

    {"error": {"code": "...", "message": "...", "details": {...}}}

`code` is a stable machine-readable string, `message` is a sentence for
people, and `details` holds field-level problems (empty when there are none).
"""

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404, JsonResponse
from django.views import defaults
from rest_framework import exceptions
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler


def error_body(code, message, details=None):
    return {"error": {"code": code, "message": message, "details": details or {}}}


def error_response(status, code, message, details=None):
    """A DRF Response in the platform's error format."""
    return Response(error_body(code, message, details), status=status)


def api_exception_handler(exc, context):
    """DRF exception handler: reuse DRF's status codes and headers, then
    rewrite the body into the platform's error format."""
    if isinstance(exc, Http404):
        exc = exceptions.NotFound(str(exc) or None)
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()

    response = drf_exception_handler(exc, context)
    if response is None:
        return None  # not an API exception: Django's 500 handler takes over

    if isinstance(exc, exceptions.ValidationError):
        details = exc.detail if isinstance(exc.detail, dict) else {"non_field_errors": exc.detail}
        response.data = error_body(
            "validation_error", "Some fields are invalid. See details for each one.", details
        )
    else:
        response.data = error_body(exc.default_code, str(exc.detail))
    return response


def _wants_json(request):
    return request.path.startswith("/api/")


def page_not_found(request, exception):
    """404 handler: JSON for API URLs, the normal HTML page everywhere else."""
    if _wants_json(request):
        body = error_body(
            "not_found",
            "No API endpoint matches this URL. Check the path, including the trailing slash.",
        )
        return JsonResponse(body, status=404)
    return defaults.page_not_found(request, exception)


def server_error(request):
    """500 handler: JSON for API URLs, the normal HTML page everywhere else."""
    if _wants_json(request):
        body = error_body("server_error", "Something went wrong on the server. Try again later.")
        return JsonResponse(body, status=500)
    return defaults.server_error(request)
