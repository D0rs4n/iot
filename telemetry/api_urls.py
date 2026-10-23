from django.urls import path

from . import api

urlpatterns = [
    # Device-facing. The device ID is matched as plain text, not as a UUID, so
    # a malformed ID gets the same 401 as an unknown one. The trailing slash is
    # optional here because simple device firmware often leaves it out.
    path(
        "devices/<str:device_id>/telemetry/",
        api.TelemetryIngestView.as_view(),
        name="api-telemetry",
    ),
    path("devices/<str:device_id>/telemetry", api.TelemetryIngestView.as_view()),
    # User-facing.
    path("devices/<uuid:device_id>/readings/", api.ReadingListView.as_view(), name="api-readings"),
    path(
        "devices/<uuid:device_id>/readings/latest/",
        api.LatestReadingsView.as_view(),
        name="api-readings-latest",
    ),
    path(
        "devices/<uuid:device_id>/readings/stats/",
        api.ReadingStatsView.as_view(),
        name="api-readings-stats",
    ),
    path("devices/<uuid:device_id>/messages/", api.MessageListView.as_view(), name="api-messages"),
    path(
        "devices/<uuid:device_id>/readings/export/",
        api.ReadingExportView.as_view(),
        name="api-readings-export",
    ),
]
