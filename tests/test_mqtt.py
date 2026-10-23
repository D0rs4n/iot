"""The MQTT message handler (no broker needed) and the listener's callbacks."""

import json
import logging
from types import SimpleNamespace

import pytest

from devices.models import Device
from telemetry.management.commands.run_mqtt_listener import Command
from telemetry.models import Reading, TelemetryMessage
from telemetry.mqtt import TOPIC_FILTER, device_id_from_topic, handle_message


def topic_for(device_id):
    return f"iot/devices/{device_id}/telemetry"


def payload(api_key, **fields):
    body = {"readings": {"temperature": 22.4, "humidity": 41}, "api_key": api_key}
    body.update(fields)
    return json.dumps(body).encode()


def assert_nothing_stored():
    assert TelemetryMessage.objects.count() == 0
    assert Reading.objects.count() == 0


def test_topic_filter_matches_topic_format():
    assert TOPIC_FILTER == "iot/devices/+/telemetry"
    assert device_id_from_topic("iot/devices/abc/telemetry") == "abc"
    assert device_id_from_topic("iot/devices/abc/status") is None
    assert device_id_from_topic("iot/devices//telemetry") is None
    assert device_id_from_topic("iot/devices/a/b/telemetry") is None
    assert device_id_from_topic("x/iot/devices/abc/telemetry") is None


def test_valid_message_is_stored(device, api_key):
    result = handle_message(topic_for(device.pk), payload(api_key, units={"temperature": "°C"}))

    assert result.accepted
    assert result.code == "stored"
    message = TelemetryMessage.objects.get()
    assert result.message_id == message.pk
    assert message.protocol == "mqtt"
    assert Reading.objects.count() == 2
    assert Reading.objects.get(metric="temperature").unit == "°C"
    device.refresh_from_db()
    assert device.last_protocol == "mqtt"


def test_api_key_is_not_stored_with_the_payload(device, api_key):
    handle_message(topic_for(device.pk), payload(api_key))
    stored = TelemetryMessage.objects.get().payload
    assert "api_key" not in stored
    assert api_key not in json.dumps(stored)


def test_accepted_message_is_logged(device, api_key, caplog):
    with caplog.at_level(logging.INFO, logger="telemetry.mqtt"):
        handle_message(topic_for(device.pk), payload(api_key))
    assert "MQTT accepted" in caplog.text
    assert api_key not in caplog.text


@pytest.mark.parametrize(
    "topic",
    ["iot/devices/telemetry", "iot/devices/x/status", "other/topic", "iot/devices/a/b/telemetry"],
)
def test_bad_topic_stores_nothing(api_key, topic, caplog):
    result = handle_message(topic, payload(api_key))
    assert not result.accepted
    assert result.code == "bad_topic"
    assert "MQTT rejected" in caplog.text
    assert_nothing_stored()


@pytest.mark.parametrize(
    "raw", [b"not json", b"[1, 2]", b"\xff\xfe", b"", b'{"readings": {"t": NaN}}']
)
def test_bad_json_stores_nothing(device, raw):
    result = handle_message(topic_for(device.pk), raw)
    assert not result.accepted
    assert result.code == "invalid_payload"
    assert_nothing_stored()


def test_wrong_key_stores_nothing(device, api_key, caplog):
    result = handle_message(topic_for(device.pk), payload("dk_wrong"))
    assert not result.accepted
    assert result.code == "invalid_credentials"
    assert "invalid_credentials" in caplog.text
    assert_nothing_stored()


def test_missing_key_stores_nothing(device):
    raw = json.dumps({"readings": {"t": 1}}).encode()
    assert handle_message(topic_for(device.pk), raw).code == "invalid_credentials"
    assert_nothing_stored()


def test_unknown_device_stores_nothing(api_key):
    result = handle_message(topic_for("8c6f1f8e-8f0e-4a59-9d2f-0d3c1e7a5b11"), payload(api_key))
    assert result.code == "invalid_credentials"
    assert handle_message(topic_for("not-a-uuid"), payload(api_key)).code == "invalid_credentials"
    assert_nothing_stored()


def test_inactive_device_stores_nothing(device, api_key):
    Device.objects.filter(pk=device.pk).update(is_active=False)
    assert handle_message(topic_for(device.pk), payload(api_key)).code == "device_inactive"
    assert_nothing_stored()


def test_invalid_readings_store_nothing_and_report_details(device, api_key):
    result = handle_message(topic_for(device.pk), payload(api_key, readings={"t": True}))
    assert result.code == "invalid_payload"
    assert "readings.t" in result.details
    assert_nothing_stored()


def test_oversized_message_stores_nothing(device, api_key):
    raw = payload(api_key, units={"temperature": "x" * 20_000})
    assert handle_message(topic_for(device.pk), raw).code == "payload_too_large"
    assert_nothing_stored()


def test_control_characters_in_topic_are_escaped_in_logs(api_key, caplog):
    handle_message("evil\nFAKE LOG LINE", payload(api_key))
    assert "\nFAKE LOG LINE" not in caplog.text
    assert "\\nFAKE LOG LINE" in caplog.text


# --- Listener callbacks (without a broker) ----------------------------------


def make_listener(tmp_path):
    listener = Command()
    listener.health_file = tmp_path / "connected"
    return listener


# The listener closes stale database connections around each message. Inside
# the usual per-test transaction that would close the test's own connection on
# PostgreSQL, so these tests use real transactions, as in production.
@pytest.mark.django_db(transaction=True)
def test_listener_on_message_stores_data(tmp_path, device, api_key):
    listener = make_listener(tmp_path)
    message = SimpleNamespace(topic=topic_for(device.pk), payload=payload(api_key))
    listener.on_message(client=None, userdata=None, message=message)
    assert TelemetryMessage.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_listener_survives_unexpected_errors(tmp_path, monkeypatch, caplog):
    def broken(topic, payload):
        raise RuntimeError("database is down")

    monkeypatch.setattr("telemetry.management.commands.run_mqtt_listener.handle_message", broken)
    listener = make_listener(tmp_path)
    message = SimpleNamespace(topic="iot/devices/x/telemetry", payload=b"{}")
    listener.on_message(client=None, userdata=None, message=message)  # must not raise
    assert "Unexpected error" in caplog.text


def test_listener_subscribes_with_qos_1_on_every_connect(tmp_path):
    subscriptions = []
    client = SimpleNamespace(subscribe=lambda topic, qos: subscriptions.append((topic, qos)))
    ok = SimpleNamespace(is_failure=False)
    flags = SimpleNamespace(session_present=True)
    listener = make_listener(tmp_path)

    listener.on_connect(client, None, flags, ok, None)
    listener.on_connect(client, None, flags, ok, None)  # a reconnect
    assert subscriptions == [("iot/devices/+/telemetry", 1)] * 2


def test_listener_health_file_follows_subscription_state(tmp_path):
    listener = make_listener(tmp_path)
    granted = SimpleNamespace(is_failure=False)
    listener.on_subscribe(None, None, 1, [granted], None)
    assert listener.health_file.exists()
    listener.on_disconnect(None, None, None, SimpleNamespace(is_failure=True), None)
    assert not listener.health_file.exists()
