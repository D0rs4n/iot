"""Telemetry ingestion: the one code path for data arriving over HTTP or MQTT.

Both the HTTP view (telemetry/api.py) and the MQTT listener (telemetry/mqtt.py)
call `ingest()`. It authenticates the device, validates and normalises the
payload, and stores it. All validation rules live in this module, so both
protocols behave identically.

Accepted payload (the same JSON for both protocols):

    {"timestamp": "2026-10-23T14:05:00Z",          optional, ISO 8601 with timezone
     "readings": {"temperature": 22.4, "humidity": 41},   1 to 32 metrics
     "units": {"temperature": "°C", "humidity": "%"}}     optional
"""

import json
import math
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from django.db import transaction
from django.utils import timezone

from devices.models import Device

from .models import Reading, TelemetryMessage

MAX_PAYLOAD_BYTES = 16 * 1024
MAX_METRICS = 32
MAX_UNIT_LENGTH = 32
MAX_FUTURE_SKEW = timedelta(minutes=5)
METRIC_NAME = re.compile(r"[A-Za-z0-9_.-]{1,64}")  # used with fullmatch()
ALLOWED_FIELDS = ("timestamp", "readings", "units")

READINGS_HINT = 'an object of metric names to numbers, e.g. {"temperature": 22.4}'
TIMESTAMP_HINT = "Use ISO 8601 with a timezone, e.g. 2026-10-23T14:05:00Z."


# --- Errors -----------------------------------------------------------------
# Each error has a stable `code` and a human-readable `message`. The HTTP view
# maps them to status codes; the MQTT listener logs them.


class IngestError(Exception):
    code = "ingest_error"
    message = "The message was rejected."

    def __init__(self, message=None, details=None):
        self.message = message or self.message
        self.details = details or {}
        super().__init__(self.message)


class InvalidCredentials(IngestError):
    # Deliberately the same for "no such device" and "wrong key", so nobody
    # can find out which device IDs exist by trying them.
    code = "invalid_credentials"
    message = "Unknown device or wrong API key."


class DeviceInactive(IngestError):
    code = "device_inactive"
    message = "This device is deactivated. Activate it on its device page to accept data again."


class InvalidPayload(IngestError):
    code = "invalid_payload"
    message = "The payload is invalid. See details for each field."


class PayloadTooLarge(InvalidPayload):
    code = "payload_too_large"


@dataclass(frozen=True)
class CleanPayload:
    """A validated payload, ready to store."""

    timestamp: datetime | None  # None means "use the receive time"
    readings: dict[str, float]
    units: dict[str, str]


@dataclass(frozen=True)
class IngestResult:
    message: TelemetryMessage
    readings_stored: int


# --- Steps ------------------------------------------------------------------


def authenticate_device(device_id, api_key):
    """Return the active device that owns api_key, or raise.

    The key is checked before the active flag, so the "deactivated" answer is
    only ever given to someone who already holds the device's key.
    """
    try:
        device_uuid = uuid.UUID(str(device_id))
    except ValueError:
        raise InvalidCredentials() from None

    device = Device.objects.filter(pk=device_uuid).first()
    if device is None or not isinstance(api_key, str) or not device.check_api_key(api_key):
        raise InvalidCredentials()
    if not device.is_active:
        raise DeviceInactive()
    return device


def _reject_json_constant(name):
    # Python's json module accepts NaN, Infinity and -Infinity; JSON does not.
    raise ValueError(f"{name} is not allowed; send finite numbers only")


def decode_payload(raw):
    """Turn raw bytes (HTTP body or MQTT payload) into a dict, or raise InvalidPayload."""
    if len(raw) > MAX_PAYLOAD_BYTES:
        raise PayloadTooLarge(
            f"The payload is {len(raw)} bytes; the limit is {MAX_PAYLOAD_BYTES} bytes (16 KB)."
        )
    try:
        text = bytes(raw).decode("utf-8")
    except UnicodeDecodeError:
        raise InvalidPayload("The payload is not UTF-8 text. Send JSON encoded as UTF-8.") from None
    try:
        data = json.loads(text, parse_constant=_reject_json_constant)
    except ValueError as error:
        raise InvalidPayload(f"The payload is not valid JSON: {error}.") from None
    if not isinstance(data, dict):
        raise InvalidPayload(f"The payload must be a JSON object with readings: {READINGS_HINT}.")
    return data


def _validate_timestamp(value, received_at):
    """Return (aware UTC datetime or None, error message or None)."""
    if value is None:
        return None, None
    if not isinstance(value, str):
        return None, f"Must be a string. {TIMESTAMP_HINT}"
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None, f"Not a valid date and time. {TIMESTAMP_HINT}"
    if parsed.tzinfo is None:
        return None, "The timestamp has no timezone. Add Z for UTC or an offset like +02:00."
    if parsed > received_at + MAX_FUTURE_SKEW:
        return None, "The timestamp is more than 5 minutes in the future. Check the device clock."
    return parsed.astimezone(UTC), None


def _validate_value(value):
    """Return an error message for a reading value, or None if it is a finite number."""
    # bool is a subclass of int in Python, so True would otherwise pass as 1.
    if isinstance(value, bool) or not isinstance(value, int | float):
        return "Must be a number (true, false, strings and null are not allowed)."
    try:
        number = float(value)
    except OverflowError:  # an integer too large for a float
        return "The number is too large."
    if not math.isfinite(number):  # e.g. 1e999 parses as infinity
        return "Must be a finite number."
    return None


def validate_payload(data, received_at):
    """Check a decoded payload against every rule. Returns a CleanPayload or
    raises InvalidPayload with one entry per problem in `details`."""
    errors = {}

    for field in data:
        if field not in ALLOWED_FIELDS:
            errors[field] = [f"Unknown field. Allowed fields: {', '.join(ALLOWED_FIELDS)}."]

    timestamp, problem = _validate_timestamp(data.get("timestamp"), received_at)
    if problem:
        errors["timestamp"] = [problem]

    readings = data.get("readings")
    clean_readings = {}
    if readings is None:
        errors["readings"] = [f"This field is required: {READINGS_HINT}."]
    elif not isinstance(readings, dict):
        errors["readings"] = [f"Must be {READINGS_HINT}."]
    elif not 1 <= len(readings) <= MAX_METRICS:
        errors["readings"] = [f"Send between 1 and {MAX_METRICS} metrics (got {len(readings)})."]
    else:
        for name, value in readings.items():
            if not METRIC_NAME.fullmatch(name):
                errors[f"readings.{name}"] = [
                    "Invalid metric name: use 1 to 64 letters, digits, '_', '.' or '-'."
                ]
            elif problem := _validate_value(value):
                errors[f"readings.{name}"] = [problem]
            else:
                clean_readings[name] = float(value)

    units = data.get("units")
    clean_units = {}
    if units is not None and not isinstance(units, dict):
        errors["units"] = [
            'Must be an object of metric names to unit text, e.g. {"temperature": "°C"}.'
        ]
    elif units:
        for name, unit in units.items():
            if not isinstance(readings, dict) or name not in readings:
                errors[f"units.{name}"] = ["There is no reading with this name in the message."]
            elif not isinstance(unit, str) or len(unit) > MAX_UNIT_LENGTH:
                errors[f"units.{name}"] = [f"Must be text of at most {MAX_UNIT_LENGTH} characters."]
            else:
                clean_units[name] = unit

    if errors:
        raise InvalidPayload(details=errors)
    return CleanPayload(timestamp=timestamp, readings=clean_readings, units=clean_units)


# --- Entry point ------------------------------------------------------------


def ingest(device_id, api_key, payload, protocol, received_at=None):
    """Authenticate, validate, normalise and store one telemetry message.

    device_id: the device UUID from the URL or MQTT topic (any type; bad IDs
               are treated like unknown devices).
    api_key:   the key from the X-API-Key header or the MQTT payload.
    payload:   raw bytes, or a dict that is already decoded (the MQTT listener
               decodes first because the API key is inside the JSON).
    protocol:  Protocol.HTTP or Protocol.MQTT.
    received_at: when the message arrived; defaults to now. Only seed_demo
               passes it, to load history through this same code path.

    Returns an IngestResult. Raises InvalidCredentials, DeviceInactive,
    InvalidPayload or PayloadTooLarge; nothing is stored in that case.
    """
    received_at = received_at or timezone.now()
    device = authenticate_device(device_id, api_key)
    data = decode_payload(payload) if isinstance(payload, bytes | bytearray) else payload
    if not isinstance(data, dict):
        raise InvalidPayload(f"The payload must be a JSON object with readings: {READINGS_HINT}.")
    clean = validate_payload(data, received_at)

    with transaction.atomic():
        message = TelemetryMessage.objects.create(
            device=device,
            protocol=protocol,
            received_at=received_at,
            device_timestamp=clean.timestamp,
            payload=data,
        )
        Reading.objects.bulk_create(
            Reading(
                message=message,
                device=device,
                metric=name,
                value=value,
                unit=clean.units.get(name, ""),
                timestamp=clean.timestamp or received_at,
            )
            for name, value in clean.readings.items()
        )
        # update() touches only these two columns, so it cannot overwrite a
        # concurrent edit of the device's name or description.
        Device.objects.filter(pk=device.pk).update(last_seen_at=received_at, last_protocol=protocol)

    return IngestResult(message=message, readings_stored=len(clean.readings))
