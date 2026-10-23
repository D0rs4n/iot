"""MQTT ingestion: turn one broker message into a stored TelemetryMessage.

`handle_message(topic, payload)` is a plain function with no broker
connection, so tests can call it directly. The long-running subscriber
(`manage.py run_mqtt_listener`) calls it for every message it receives.

Topic:    iot/devices/{device_id}/telemetry
Payload:  the same JSON as the HTTP API, plus "api_key" (MQTT 3.1.1 has no
          headers, so the key travels inside the message).
"""

import logging
import re
from dataclasses import dataclass, field

from devices.models import Protocol

from .services import IngestError, decode_payload, ingest

logger = logging.getLogger(__name__)

# What the listener subscribes to, and the pattern that extracts the device ID.
TOPIC_FILTER = "iot/devices/+/telemetry"
TOPIC_PATTERN = re.compile(r"iot/devices/([^/]+)/telemetry")


@dataclass(frozen=True)
class MessageResult:
    """Outcome of one MQTT message, for logging and tests."""

    accepted: bool
    code: str  # "stored", or the error code (e.g. "invalid_credentials")
    message: str
    device_id: str | None = None
    message_id: int | None = None
    details: dict = field(default_factory=dict)


def device_id_from_topic(topic):
    """The {device_id} part of iot/devices/{device_id}/telemetry, or None."""
    match = TOPIC_PATTERN.fullmatch(topic)
    return match.group(1) if match else None


def handle_message(topic, payload):
    """Validate and store one MQTT message. Never raises for bad input.

    Rejected messages are logged with the reason and dropped: MQTT has no way
    to send an error back to the publisher.
    """
    device_id = device_id_from_topic(topic)
    if device_id is None:
        result = MessageResult(
            accepted=False,
            code="bad_topic",
            message="Topic must be iot/devices/<device_id>/telemetry.",
        )
    else:
        try:
            # Decode first: the API key is inside the JSON. decode_payload()
            # enforces the same size and strict-JSON rules as the HTTP path.
            data = decode_payload(payload)
            api_key = data.pop("api_key", None)  # never stored with the payload
            stored = ingest(device_id, api_key, data, Protocol.MQTT)
        except IngestError as error:
            result = MessageResult(
                accepted=False,
                code=error.code,
                message=error.message,
                device_id=device_id,
                details=error.details,
            )
        else:
            result = MessageResult(
                accepted=True,
                code="stored",
                message=f"Stored {stored.readings_stored} reading(s).",
                device_id=device_id,
                message_id=stored.message.pk,
            )

    if result.accepted:
        logger.info(
            "MQTT accepted: device=%s message_id=%s %s",
            result.device_id,
            result.message_id,
            result.message,
        )
    else:
        logger.warning(
            "MQTT rejected: topic=%r reason=%s: %s%s",  # %r escapes control characters
            topic,
            result.code,
            result.message,
            f" details={result.details}" if result.details else "",
        )
    return result
