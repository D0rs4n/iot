"""The shared ingestion service: every validation rule and authentication case."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from django.utils import timezone

from devices.models import Protocol
from devices.services import rotate_api_key
from telemetry.models import Reading, TelemetryMessage
from telemetry.services import (
    MAX_PAYLOAD_BYTES,
    DeviceInactive,
    InvalidCredentials,
    InvalidPayload,
    PayloadTooLarge,
    decode_payload,
    ingest,
)

VALID = {
    "timestamp": "2026-10-23T14:05:00Z",
    "readings": {"temperature": 22.4, "humidity": 41},
    "units": {"temperature": "°C", "humidity": "%"},
}


def encode(payload):
    return json.dumps(payload).encode()


def assert_nothing_stored():
    assert TelemetryMessage.objects.count() == 0
    assert Reading.objects.count() == 0


def rejected_fields(device, api_key, payload):
    """Ingest a payload that must be rejected; return the fields in error."""
    with pytest.raises(InvalidPayload) as caught:
        ingest(device.pk, api_key, payload, Protocol.HTTP)
    assert_nothing_stored()
    return set(caught.value.details)


# --- Accepted payloads ------------------------------------------------------


@pytest.fixture(autouse=True)
def fixed_now(monkeypatch):
    """Pretend it is 2026-10-23 14:06 UTC so VALID's timestamp is in the past."""
    now = datetime(2026, 10, 23, 14, 6, tzinfo=UTC)
    monkeypatch.setattr(timezone, "now", lambda: now)
    return now


def test_valid_payload_is_stored(device, api_key, fixed_now):
    result = ingest(device.pk, api_key, encode(VALID), Protocol.HTTP)

    assert result.readings_stored == 2
    message = TelemetryMessage.objects.get()
    assert message.protocol == "http"
    assert message.received_at == fixed_now
    assert message.device_timestamp == datetime(2026, 10, 23, 14, 5, tzinfo=UTC)
    assert message.payload == VALID

    readings = {r.metric: r for r in Reading.objects.all()}
    assert readings["temperature"].value == 22.4
    assert readings["temperature"].unit == "°C"
    assert readings["humidity"].value == 41.0
    assert readings["humidity"].timestamp == message.device_timestamp

    device.refresh_from_db()
    assert device.last_seen_at == fixed_now
    assert device.last_protocol == "http"


def test_timestamp_defaults_to_receive_time(device, api_key, fixed_now):
    ingest(device.pk, api_key, encode({"readings": {"temperature": 20}}), Protocol.MQTT)
    message = TelemetryMessage.objects.get()
    assert message.device_timestamp is None
    assert Reading.objects.get().timestamp == fixed_now
    assert Reading.objects.get().unit == ""


def test_timestamp_with_offset_is_stored_in_utc(device, api_key):
    payload = {"timestamp": "2026-10-23T16:00:00+02:00", "readings": {"t": 1}}
    ingest(device.pk, api_key, encode(payload), Protocol.HTTP)
    assert Reading.objects.get().timestamp == datetime(2026, 10, 23, 14, 0, tzinfo=UTC)


def test_timestamp_slightly_in_the_future_is_accepted(device, api_key, fixed_now):
    soon = (fixed_now + timedelta(minutes=4)).isoformat()
    ingest(device.pk, api_key, encode({"timestamp": soon, "readings": {"t": 1}}), Protocol.HTTP)
    assert Reading.objects.count() == 1


def test_already_decoded_dict_is_accepted(device, api_key):
    """The MQTT listener passes a dict because it decodes the JSON first."""
    result = ingest(device.pk, api_key, dict(VALID), Protocol.MQTT)
    assert result.readings_stored == 2
    assert TelemetryMessage.objects.get().protocol == "mqtt"


def test_exactly_32_metrics_are_accepted(device, api_key):
    readings = {f"m{i}": i for i in range(32)}
    assert ingest(device.pk, api_key, encode({"readings": readings}), "http").readings_stored == 32


def test_metric_name_characters(device, api_key):
    readings = {"Temp_1.a-b": 1, "x" * 64: 2}
    assert ingest(device.pk, api_key, encode({"readings": readings}), "http").readings_stored == 2


# --- Rejected payloads ------------------------------------------------------


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"timestamp": "2026-10-23T14:05:00", "readings": {"t": 1}}, "timestamp"),  # no timezone
        ({"timestamp": "yesterday", "readings": {"t": 1}}, "timestamp"),
        ({"timestamp": 1761228300, "readings": {"t": 1}}, "timestamp"),  # epoch number
        ({"timestamp": "2026-10-23T14:12:00Z", "readings": {"t": 1}}, "timestamp"),  # +6 min
        ({}, "readings"),
        ({"readings": None}, "readings"),
        ({"readings": [22.4]}, "readings"),
        ({"readings": {}}, "readings"),
        ({"readings": {f"m{i}": i for i in range(33)}}, "readings"),
        ({"readings": {"bad name": 1}}, "readings.bad name"),
        ({"readings": {"x" * 65: 1}}, "readings." + "x" * 65),
        ({"readings": {"": 1}}, "readings."),
        ({"readings": {"temp\n": 1}}, "readings.temp\n"),
        ({"readings": {"on": True}}, "readings.on"),  # bool is a subclass of int
        ({"readings": {"off": False}}, "readings.off"),
        ({"readings": {"t": "22.4"}}, "readings.t"),
        ({"readings": {"t": None}}, "readings.t"),
        ({"readings": {"t": [1]}}, "readings.t"),
        ({"readings": {"t": 10**400}}, "readings.t"),  # too large for a float
        ({"readings": {"t": 1}, "units": "°C"}, "units"),
        ({"readings": {"t": 1}, "units": {"t": "x" * 33}}, "units.t"),
        ({"readings": {"t": 1}, "units": {"t": 5}}, "units.t"),
        ({"readings": {"t": 1}, "units": {"other": "%"}}, "units.other"),
        ({"readings": {"t": 1}, "api_key": "dk_x"}, "api_key"),  # HTTP uses the header
        ({"readings": {"t": 1}, "reading": {"t": 1}}, "reading"),  # unknown field (typo)
    ],
)
def test_invalid_payload_is_rejected_with_field_details(device, api_key, payload, field):
    assert field in rejected_fields(device, api_key, encode(payload))


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_non_finite_numbers_are_rejected(device, api_key, literal):
    raw = b'{"readings": {"t": ' + literal.encode() + b"}}"
    with pytest.raises(InvalidPayload):
        ingest(device.pk, api_key, raw, Protocol.HTTP)
    assert_nothing_stored()


def test_all_problems_are_reported_at_once(device, api_key):
    payload = {"timestamp": "nope", "readings": {"ok": 1, "bad": "x"}, "units": {"ghost": "%"}}
    assert rejected_fields(device, api_key, encode(payload)) == {
        "timestamp",
        "readings.bad",
        "units.ghost",
    }


@pytest.mark.parametrize(
    "raw",
    [b"not json", b'{"readings": ', b"[1, 2]", b'"text"', b"\xff\xfe\x00", b""],
)
def test_undecodable_payload_is_rejected(device, api_key, raw):
    with pytest.raises(InvalidPayload):
        ingest(device.pk, api_key, raw, Protocol.HTTP)
    assert_nothing_stored()


def test_payload_over_16_kb_is_rejected(device, api_key):
    raw = encode({"readings": {"t": 1}, "units": {"t": "x" * MAX_PAYLOAD_BYTES}})
    with pytest.raises(PayloadTooLarge):
        ingest(device.pk, api_key, raw, Protocol.HTTP)
    assert_nothing_stored()


def test_decode_payload_limit_is_exactly_16_kb():
    padding = MAX_PAYLOAD_BYTES - len(b'{"readings": {"t": 1}, "pad": ""}')
    raw = ('{"readings": {"t": 1}, "pad": "' + "x" * padding + '"}').encode()
    assert len(raw) == MAX_PAYLOAD_BYTES
    assert decode_payload(raw)["readings"] == {"t": 1}
    with pytest.raises(PayloadTooLarge):
        decode_payload(raw + b" ")


# --- Device authentication --------------------------------------------------


def test_wrong_key_is_rejected(device, api_key):
    with pytest.raises(InvalidCredentials):
        ingest(device.pk, api_key[:-1] + "x", encode(VALID), Protocol.HTTP)
    assert_nothing_stored()


@pytest.mark.parametrize("key", [None, "", 12345])
def test_missing_or_non_text_key_is_rejected(device, key):
    with pytest.raises(InvalidCredentials):
        ingest(device.pk, key, encode(VALID), Protocol.HTTP)


@pytest.mark.parametrize(
    "device_id", ["8c6f1f8e-8f0e-4a59-9d2f-0d3c1e7a5b11", "not-a-uuid", None, ""]
)
def test_unknown_or_malformed_device_id_gets_the_same_error(api_key, device_id):
    with pytest.raises(InvalidCredentials) as caught:
        ingest(device_id, api_key, encode(VALID), Protocol.HTTP)
    assert caught.value.message == InvalidCredentials.message


def test_another_devices_key_is_rejected(user, device, api_key):
    from devices.services import register_device

    other_device, _ = register_device(user, "Second device")
    with pytest.raises(InvalidCredentials):
        ingest(other_device.pk, api_key, encode(VALID), Protocol.HTTP)


def test_rotated_key_stops_working_and_new_key_works(device, api_key):
    new_key = rotate_api_key(device)
    with pytest.raises(InvalidCredentials):
        ingest(device.pk, api_key, encode(VALID), Protocol.HTTP)
    assert ingest(device.pk, new_key, encode(VALID), Protocol.HTTP).readings_stored == 2


def test_inactive_device_is_rejected(device, api_key):
    device.is_active = False
    device.save()
    with pytest.raises(DeviceInactive):
        ingest(device.pk, api_key, encode(VALID), Protocol.HTTP)
    assert_nothing_stored()


def test_inactive_device_with_wrong_key_does_not_reveal_its_state(device, api_key):
    device.is_active = False
    device.save()
    with pytest.raises(InvalidCredentials):
        ingest(device.pk, "dk_wrong", encode(VALID), Protocol.HTTP)


def test_authentication_is_checked_before_the_payload(device):
    """A stranger sending garbage learns nothing beyond 'invalid credentials'."""
    with pytest.raises(InvalidCredentials):
        ingest(device.pk, "dk_wrong", b"not json", Protocol.HTTP)
