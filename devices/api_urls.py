from django.urls import path

from . import api

urlpatterns = [
    path("devices/", api.DeviceListView.as_view(), name="api-devices"),
    path("devices/<uuid:device_id>/", api.DeviceDetailView.as_view(), name="api-device-detail"),
    path(
        "devices/<uuid:device_id>/rotate-key/", api.RotateKeyView.as_view(), name="api-rotate-key"
    ),
]
