"""REST endpoints for managing your own devices.

Every query is filtered by owner, so another user's device behaves exactly
like a device that does not exist (404).
"""

from django.urls import reverse
from rest_framework import generics, serializers
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Device
from .services import register_device, rotate_api_key


def get_own_device(user, device_id):
    """The user's device with this ID, or a 404 error."""
    try:
        return Device.objects.get(owner=user, pk=device_id)
    except Device.DoesNotExist:
        raise NotFound("No device with this ID exists in your account.") from None


class DeviceSerializer(serializers.ModelSerializer):
    status = serializers.CharField(read_only=True)

    class Meta:
        model = Device
        fields = [
            "id",
            "name",
            "description",
            "location",
            "is_active",
            "status",
            "api_key_prefix",
            "created_at",
            "last_seen_at",
            "last_protocol",
        ]
        read_only_fields = ["id", "api_key_prefix", "created_at", "last_seen_at", "last_protocol"]


class DeviceListView(generics.ListCreateAPIView):
    """GET: list your devices. POST: register a device (returns its API key once)."""

    serializer_class = DeviceSerializer

    def get_queryset(self):
        return Device.objects.filter(owner=self.request.user)

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        device, api_key = register_device(
            request.user,
            name=serializer.validated_data["name"],
            description=serializer.validated_data.get("description", ""),
            location=serializer.validated_data.get("location", ""),
        )
        data = DeviceSerializer(device).data
        data["api_key"] = api_key  # the only time the full key is ever returned
        location = reverse("api-device-detail", args=[device.pk])
        return Response(data, status=201, headers={"Location": location})


class DeviceDetailView(generics.RetrieveUpdateDestroyAPIView):
    """GET, PATCH or DELETE one of your devices."""

    serializer_class = DeviceSerializer
    http_method_names = ["get", "patch", "delete", "head", "options"]

    def get_object(self):
        return get_own_device(self.request.user, self.kwargs["device_id"])


class RotateKeyView(APIView):
    """POST: replace the device's API key. The old key stops working at once."""

    def post(self, request, device_id):
        device = get_own_device(request.user, device_id)
        api_key = rotate_api_key(device)
        return Response(
            {"id": device.pk, "api_key": api_key, "api_key_prefix": device.api_key_prefix}
        )
