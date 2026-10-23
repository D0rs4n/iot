from django.db import connection
from django.http import JsonResponse


def health(request):
    """GET /healthz/: used by the Docker healthcheck. Also checks the database."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return JsonResponse({"status": "ok"})
