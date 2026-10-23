from django.db import models
from django.utils import timezone

from devices.models import Device, Protocol


class TelemetryMessage(models.Model):
    """One accepted message, stored as received (the raw log).

    The payload is the device's JSON as received, minus the API key that MQTT
    messages carry, so readings can always be traced back to their source.
    (PostgreSQL's jsonb type may store the object keys in a different order.)
    """

    device = models.ForeignKey(Device, on_delete=models.CASCADE, related_name="messages")
    protocol = models.CharField(max_length=4, choices=Protocol.choices)
    received_at = models.DateTimeField(default=timezone.now)
    device_timestamp = models.DateTimeField(null=True, blank=True)
    payload = models.JSONField()

    class Meta:
        ordering = ["-received_at", "-id"]
        indexes = [models.Index(fields=["device", "received_at"], name="message_device_received")]

    def __str__(self):
        return f"{self.device} via {self.protocol} at {self.received_at:%Y-%m-%d %H:%M:%S}"


class Reading(models.Model):
    """One metric value from a message: the normalised time series."""

    message = models.ForeignKey(TelemetryMessage, on_delete=models.CASCADE, related_name="readings")
    device = models.ForeignKey(Device, on_delete=models.CASCADE, related_name="readings")
    metric = models.CharField(max_length=64)
    value = models.FloatField()
    unit = models.CharField(max_length=32, blank=True)
    # The device's timestamp if it sent one, otherwise the time it was received.
    timestamp = models.DateTimeField()

    class Meta:
        ordering = ["-timestamp", "-id"]
        indexes = [
            # Serves every time-series query: one device, one metric, a time range.
            models.Index(fields=["device", "metric", "timestamp"], name="reading_device_metric_ts"),
        ]

    def __str__(self):
        return f"{self.metric}={self.value}{self.unit} at {self.timestamp:%Y-%m-%d %H:%M:%S}"
