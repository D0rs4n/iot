from django.contrib import admin
from django.urls import include, path

from . import views

urlpatterns = [
    path("", include("dashboard.urls")),
    path("accounts/", include("accounts.urls")),
    path("admin/", admin.site.urls),
    path("api/v1/", include("accounts.api_urls")),
    path("api/v1/", include("devices.api_urls")),
    path("api/v1/", include("telemetry.api_urls")),
    path("healthz/", views.health, name="health"),
]

# JSON errors for /api/ URLs, Django's normal pages elsewhere.
handler404 = "iotplatform.errors.page_not_found"
handler500 = "iotplatform.errors.server_error"
