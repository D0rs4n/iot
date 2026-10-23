"""Management commands: seed_demo and purge_readings."""

from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone

from accounts.models import User
from devices.models import Device
from telemetry.models import Reading, TelemetryMessage
from telemetry.services import ingest


def run(*args):
    out = StringIO()
    call_command(*args, stdout=out)
    return out.getvalue()


def test_seed_demo_creates_user_devices_and_history(db):
    output = run("seed_demo")
    user = User.objects.get(username="demo")
    assert user.check_password("iot-demo-2026")
    devices = {d.name: d for d in Device.objects.filter(owner=user)}
    assert set(devices) == {"Greenhouse sensor", "Boiler room monitor"}

    greenhouse = devices["Greenhouse sensor"]
    assert greenhouse.messages.count() == 289  # every 5 minutes for 24 hours
    span = greenhouse.readings.order_by("timestamp")
    assert span.last().timestamp - span.first().timestamp == timedelta(hours=24)
    assert set(greenhouse.messages.values_list("protocol", flat=True)) == {"http", "mqtt"}
    assert greenhouse.status == Device.Status.ONLINE
    assert devices["Boiler room monitor"].status == Device.Status.OFFLINE

    # The printed keys work for the printed device IDs.
    for device in devices.values():
        key = output.split(f"device ID: {device.pk}\n  API key:   ")[1].split()[0]
        assert device.check_api_key(key)


def test_seed_demo_can_run_twice(db):
    run("seed_demo")
    run("seed_demo")
    assert Device.objects.count() == 2
    assert User.objects.filter(username="demo").count() == 1


def test_purge_readings(device, api_key):
    now = timezone.now()
    for days_ago in (40, 10, 0):
        moment = now - timedelta(days=days_ago)
        payload = {"timestamp": moment.isoformat(), "readings": {"t": days_ago}}
        ingest(device.pk, api_key, payload, "http", received_at=moment)

    assert "would delete 1 readings" in run(
        "purge_readings", "--older-than-days", "30", "--dry-run"
    )
    assert Reading.objects.count() == 3

    output = run("purge_readings", "--older-than-days", "30")
    assert "Deleted 1 readings and 1 messages" in output
    assert sorted(Reading.objects.values_list("value", flat=True)) == [0, 10]
    assert TelemetryMessage.objects.count() == 2


def test_purge_readings_rejects_zero_days(db):
    with pytest.raises(CommandError):
        call_command("purge_readings", "--older-than-days", "0")
