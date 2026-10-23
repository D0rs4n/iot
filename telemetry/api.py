"""REST endpoints for telemetry.

- Device-facing: POST .../telemetry/ authenticates with the X-API-Key header
  only. It has no session authentication, so CSRF never applies.
- User-facing: readings, latest values, statistics and the raw message log of
  your own devices (Basic or session auth, from the project defaults).
"""

import csv

from django.core.exceptions import RequestDataTooBig
from django.db.models import Count
from django.http import StreamingHttpResponse
from django.utils.text import slugify
from rest_framework import generics, serializers
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from devices.api import get_own_device
from devices.models import Protocol
from iotplatform.errors import error_response

from . import queries
from .models import Reading, TelemetryMessage
from .services import (
    MAX_PAYLOAD_BYTES,
    DeviceInactive,
    IngestError,
    InvalidCredentials,
    InvalidPayload,
    PayloadTooLarge,
    ingest,
)

# HTTP status code for each ingestion error.
STATUS_FOR_ERROR = {
    InvalidPayload: 400,
    InvalidCredentials: 401,
    DeviceInactive: 403,
    PayloadTooLarge: 413,
}


class TelemetryIngestView(APIView):
    """POST /api/v1/devices/{device_id}/telemetry/ with header X-API-Key."""

    authentication_classes = []  # the API key is checked by the ingestion service
    permission_classes = [AllowAny]

    def post(self, request, device_id):
        try:
            body = request.body  # raw bytes: decoding and validation happen in ingest()
        except RequestDataTooBig:
            return error_response(
                413, PayloadTooLarge.code, f"The limit is {MAX_PAYLOAD_BYTES} bytes (16 KB)."
            )

        try:
            result = ingest(device_id, request.headers.get("X-API-Key"), body, Protocol.HTTP)
        except IngestError as error:
            return error_response(
                STATUS_FOR_ERROR[type(error)], error.code, error.message, error.details
            )

        return Response(
            {
                "message_id": result.message.pk,
                "readings_stored": result.readings_stored,
                "received_at": result.message.received_at,
            },
            status=201,
        )


# --- Reading queries --------------------------------------------------------


class Pagination(LimitOffsetPagination):
    default_limit = 100
    max_limit = 1000


def reading_filters(params):
    """Read ?metric=&from=&to= from the query string. Raises a 400 on bad dates."""
    errors, times = {}, {}
    for name in ("from", "to"):
        value = params.get(name)
        if not value:
            times[name] = None
            continue
        try:
            times[name] = queries.parse_time(value)
        except ValueError:
            errors[name] = [
                f"Not a valid date and time: {value!r}. Use ISO 8601, e.g. "
                "2026-10-23T14:00:00Z, and write '+' as %2B in URLs."
            ]
    if not errors and times["from"] and times["to"] and times["from"] >= times["to"]:
        errors["from"] = ["Must be earlier than 'to'."]
    if errors:
        raise ValidationError(errors)
    return params.get("metric") or None, times["from"], times["to"]


class ReadingSerializer(serializers.ModelSerializer):
    message_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = Reading
        fields = ["id", "metric", "value", "unit", "timestamp", "message_id"]


class ReadingListView(generics.ListAPIView):
    """GET .../readings/?metric=&from=&to=&limit=&offset= (newest first)."""

    serializer_class = ReadingSerializer
    pagination_class = Pagination

    def get_queryset(self):
        device = get_own_device(self.request.user, self.kwargs["device_id"])
        metric, start, end = reading_filters(self.request.query_params)
        return queries.readings_for(device, metric, start, end)


class LatestReadingsView(APIView):
    """GET .../readings/latest/: the newest value of every metric, plus status.

    The device page polls this every 5 seconds.
    """

    def get(self, request, device_id):
        device = get_own_device(request.user, device_id)
        readings = ReadingSerializer(queries.latest_readings(device), many=True).data
        return Response(
            {
                "device_id": device.pk,
                "status": device.status,
                "last_seen_at": device.last_seen_at,
                "last_protocol": device.last_protocol,
                "readings": readings,
            }
        )


class ReadingStatsView(APIView):
    """GET .../readings/stats/?metric=&from=&to=: statistics per metric."""

    def get(self, request, device_id):
        device = get_own_device(request.user, device_id)
        metric, start, end = reading_filters(request.query_params)
        stats = queries.reading_stats(queries.readings_for(device, metric, start, end))
        return Response({"device_id": device.pk, "from": start, "to": end, "metrics": list(stats)})


class MessageSerializer(serializers.ModelSerializer):
    readings_count = serializers.IntegerField(read_only=True)  # annotated in the view

    class Meta:
        model = TelemetryMessage
        fields = ["id", "protocol", "received_at", "device_timestamp", "payload", "readings_count"]


class MessageListView(generics.ListAPIView):
    """GET .../messages/: the raw message log, newest first."""

    serializer_class = MessageSerializer
    pagination_class = Pagination

    def get_queryset(self):
        device = get_own_device(self.request.user, self.kwargs["device_id"])
        return device.messages.annotate(readings_count=Count("readings")).order_by(
            "-received_at", "-id"
        )


# --- CSV export -------------------------------------------------------------


class _Echo:
    """A file-like object for csv.writer that returns each line instead of storing it."""

    def write(self, value):
        return value


def spreadsheet_safe(text):
    """Stop spreadsheet apps from treating text such as "=HYPERLINK(...)" as a formula."""
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


class ReadingExportView(APIView):
    """GET .../readings/export/?metric=&from=&to=: readings as a CSV download.

    Rows are streamed oldest first, so large exports never sit in memory.
    """

    def get(self, request, device_id):
        device = get_own_device(request.user, device_id)
        metric, start, end = reading_filters(request.query_params)
        readings = (
            queries.readings_for(device, metric, start, end)
            .order_by("timestamp", "id")
            .select_related("message")
        )
        writer = csv.writer(_Echo())

        def rows():
            yield writer.writerow(
                ["timestamp", "metric", "value", "unit", "protocol", "message_id"]
            )
            for reading in readings.iterator(chunk_size=2000):
                yield writer.writerow(
                    [
                        reading.timestamp.isoformat().replace("+00:00", "Z"),
                        spreadsheet_safe(reading.metric),
                        reading.value,
                        spreadsheet_safe(reading.unit),
                        reading.message.protocol,
                        reading.message_id,
                    ]
                )

        filename = f"{slugify(device.name) or 'device'}-readings.csv"
        response = StreamingHttpResponse(rows(), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response
