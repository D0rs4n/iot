from django.urls import path

from . import views

app_name = "dashboard"

urlpatterns = [
    path("", views.home, name="home"),
    path("devices/new/", views.device_create, name="device_create"),
    path("devices/<uuid:device_id>/", views.device_detail, name="device_detail"),
    path("devices/<uuid:device_id>/key/", views.device_key, name="device_key"),
    path("devices/<uuid:device_id>/edit/", views.device_edit, name="device_edit"),
    path("devices/<uuid:device_id>/rotate-key/", views.device_rotate_key, name="device_rotate_key"),
    path(
        "devices/<uuid:device_id>/toggle-active/", views.device_toggle_active, name="device_toggle"
    ),
    path("devices/<uuid:device_id>/delete/", views.device_delete, name="device_delete"),
    path("devices/<uuid:device_id>/chart-data/", views.chart_data, name="chart_data"),
]
