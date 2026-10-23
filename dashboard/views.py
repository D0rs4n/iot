"""Server-rendered pages: the device list, device pages and device actions.

Every view looks devices up with owner=request.user, so another user's
device returns 404 exactly like a device that does not exist.
"""

from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Prefetch
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from devices.models import Device
from devices.services import register_device, rotate_api_key
from iotplatform.errors import error_body
from telemetry import queries
from telemetry.models import Reading

from .forms import DeviceForm

# Time ranges offered by the chart on the device page: value -> (label, length).
CHART_RANGES = {
    "1h": ("1 h", timedelta(hours=1)),
    "24h": ("24 h", timedelta(hours=24)),
    "7d": ("7 d", timedelta(days=7)),
}

# Session key that carries a freshly generated API key to the page that shows
# it. It is removed the first time that page is displayed.
NEW_KEY_SESSION_KEY = "new_api_key"


def own_device(request, device_id):
    return get_object_or_404(Device, pk=device_id, owner=request.user)


def example_context(request, device, api_key=None):
    """Values for the ready-to-run curl / mosquitto_pub / Postman examples."""
    return {
        "example_api_key": api_key or "YOUR_API_KEY",
        "example_has_key": api_key is not None,
        "base_url": request.build_absolute_uri("/").rstrip("/"),
        "telemetry_path": f"/api/v1/devices/{device.pk}/telemetry/",
        "mqtt_host": settings.MQTT_PUBLIC_HOST,
        "mqtt_port": settings.MQTT_PUBLIC_PORT,
        "mqtt_username": settings.MQTT_DEVICE_USERNAME,
        "mqtt_password": settings.MQTT_DEVICE_PASSWORD,
        "mqtt_topic": f"iot/devices/{device.pk}/telemetry",
    }


@login_required
@require_GET
def home(request):
    """The user's devices as asset tags, with status and latest values."""
    devices = list(request.user.devices.annotate(message_count=Count("messages")))
    for device in devices:
        device.latest = list(queries.latest_readings(device))
    online = sum(device.status == Device.Status.ONLINE for device in devices)
    return render(request, "dashboard/home.html", {"devices": devices, "online_count": online})


@login_required
@require_http_methods(["GET", "POST"])
def device_create(request):
    form = DeviceForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        device, api_key = register_device(request.user, **form.cleaned_data)
        request.session[NEW_KEY_SESSION_KEY] = {"device_id": str(device.pk), "api_key": api_key}
        return redirect("dashboard:device_key", device_id=device.pk)
    return render(request, "dashboard/device_form.html", {"form": form, "device": None})


@login_required
@require_GET
def device_key(request, device_id):
    """Show a new API key once, with ready-to-run examples for this device."""
    device = own_device(request, device_id)
    pending = request.session.get(NEW_KEY_SESSION_KEY)
    api_key = None
    if pending and pending["device_id"] == str(device.pk):
        api_key = pending["api_key"]
        del request.session[NEW_KEY_SESSION_KEY]  # shown once, then gone
    context = {"device": device, "api_key": api_key, **example_context(request, device, api_key)}
    return render(request, "dashboard/device_key.html", context)


@login_required
@require_GET
def device_detail(request, device_id):
    device = own_device(request, device_id)
    metrics = list(device.readings.order_by("metric").values_list("metric", flat=True).distinct())
    recent_messages = device.messages.order_by("-received_at", "-id").prefetch_related(
        Prefetch("readings", queryset=Reading.objects.order_by("metric"))
    )
    context = {
        "device": device,
        "latest": list(queries.latest_readings(device)),
        "metrics": metrics,
        "recent_messages": recent_messages[:10],
        "message_count": device.messages.count(),
        "chart_ranges": [(value, label) for value, (label, _) in CHART_RANGES.items()],
        **example_context(request, device),
    }
    return render(request, "dashboard/device_detail.html", context)


@login_required
@require_http_methods(["GET", "POST"])
def device_edit(request, device_id):
    device = own_device(request, device_id)
    form = DeviceForm(request.POST or None, instance=device)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Device details saved.")
        return redirect("dashboard:device_detail", device_id=device.pk)
    return render(request, "dashboard/device_form.html", {"form": form, "device": device})


@login_required
@require_http_methods(["GET", "POST"])
def device_rotate_key(request, device_id):
    """GET asks for confirmation; POST replaces the key and shows the new one."""
    device = own_device(request, device_id)
    if request.method == "POST":
        api_key = rotate_api_key(device)
        request.session[NEW_KEY_SESSION_KEY] = {"device_id": str(device.pk), "api_key": api_key}
        return redirect("dashboard:device_key", device_id=device.pk)
    return render(request, "dashboard/device_confirm.html", {"device": device, "action": "rotate"})


@login_required
@require_POST
def device_toggle_active(request, device_id):
    device = own_device(request, device_id)
    device.is_active = not device.is_active
    device.save(update_fields=["is_active"])
    if device.is_active:
        messages.success(request, f"{device.name} is active again and accepts data.")
    else:
        messages.success(
            request,
            f"{device.name} is deactivated. Its data is kept, but new messages are "
            "rejected until you activate it again.",
        )
    return redirect("dashboard:device_detail", device_id=device.pk)


@login_required
@require_http_methods(["GET", "POST"])
def device_delete(request, device_id):
    device = own_device(request, device_id)
    if request.method == "POST":
        name = device.name
        device.delete()
        messages.success(request, f"{name} and all its data were deleted.")
        return redirect("dashboard:home")
    return render(request, "dashboard/device_confirm.html", {"device": device, "action": "delete"})


@login_required
@require_GET
def chart_data(request, device_id):
    """JSON for the device page chart: one metric over 1 h, 24 h or 7 d."""
    device = own_device(request, device_id)
    metric = request.GET.get("metric", "")
    range_value = request.GET.get("range", "1h")
    if range_value not in CHART_RANGES:
        return JsonResponse(error_body("invalid_range", "Use range=1h, 24h or 7d."), status=400)
    end = timezone.now()
    start = end - CHART_RANGES[range_value][1]
    latest = queries.readings_for(device, metric=metric).first() if metric else None
    return JsonResponse(
        {
            "metric": metric,
            "unit": latest.unit if latest else "",
            "start": int(start.timestamp() * 1000),
            "end": int(end.timestamp() * 1000),
            "points": queries.chart_series(device, metric, start, end) if metric else [],
        }
    )
