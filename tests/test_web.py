"""The server-rendered web UI: pages, device actions and owner isolation."""

import json

import pytest
from django.urls import reverse

from devices.models import Device
from telemetry.services import ingest


@pytest.fixture
def alice(client, user):
    client.force_login(user)
    return client


@pytest.fixture
def bob(client, other_user):
    client.force_login(other_user)
    return client


def send(device, api_key, readings, protocol="http", **fields):
    payload = {"readings": readings, **fields}
    return ingest(device.pk, api_key, json.dumps(payload).encode(), protocol)


def url(name, device):
    return reverse(f"dashboard:{name}", args=[device.pk])


# --- Device list ------------------------------------------------------------


def test_home_empty_state_explains_next_steps(alice):
    response = alice.get(reverse("dashboard:home"))
    assert response.status_code == 200
    assert b"Connect your first device" in response.content
    assert b"Register device" in response.content


def test_home_shows_device_tag(alice, device, api_key):
    send(device, api_key, {"temperature": 22.4, "humidity": 41}, units={"temperature": "°C"})
    send(device, api_key, {"temperature": 22.5}, protocol="mqtt", units={"temperature": "°C"})
    content = alice.get(reverse("dashboard:home")).content.decode()
    assert "Greenhouse sensor" in content
    assert "led--online" in content and "Online" in content
    assert "22.5 °C" in content  # latest value, not the first one
    assert "2 messages" in content
    assert "wire--mqtt" in content  # last protocol badge
    assert str(device.pk) in content


def test_home_shows_never_seen_device(alice, device):
    content = alice.get(reverse("dashboard:home")).content.decode()
    assert "Never seen" in content
    assert "No data yet" in content


def test_home_lists_only_own_devices(bob, device):
    content = bob.get(reverse("dashboard:home")).content.decode()
    assert "Greenhouse sensor" not in content


def test_pages_require_login(client, device):
    for name in ("device_detail", "device_key", "device_edit", "device_delete", "chart_data"):
        response = client.get(url(name, device))
        assert response.status_code == 302, name
        assert response.url.startswith(reverse("login"))


# --- Registration and the one-time key --------------------------------------


def test_register_device_shows_key_once(alice, user):
    response = alice.post(
        reverse("dashboard:device_create"), {"name": "Weather station", "location": "Roof"}
    )
    device = Device.objects.get(name="Weather station")
    assert device.owner == user
    assert response.status_code == 302
    assert response.url == url("device_key", device)

    first = alice.get(response.url).content.decode()
    assert "dk_" in first
    key = first.split('<code id="api-key">')[1].split("</code>")[0]
    assert device.check_api_key(key)
    # The ready-to-run examples contain the device ID and the key.
    assert f"/api/v1/devices/{device.pk}/telemetry/" in first
    assert f"iot/devices/{device.pk}/telemetry" in first
    assert key in first.split('id="example-curl"')[1]
    assert "mosquitto_pub" in first
    assert "Postman" not in first

    second = alice.get(response.url).content.decode()
    assert key not in second
    assert "This key was already shown" in second


def test_register_device_requires_name(alice):
    response = alice.post(reverse("dashboard:device_create"), {"name": ""})
    assert response.status_code == 200
    assert b"errorlist" in response.content
    assert not Device.objects.exists()


def test_key_page_of_other_users_device_is_404(bob, device):
    assert bob.get(url("device_key", device)).status_code == 404


# --- Device page ------------------------------------------------------------


def test_device_page_without_data_shows_how_to_send_the_first_reading(alice, device):
    content = alice.get(url("device_detail", device)).content.decode()
    assert "Send the first reading" in content
    assert "YOUR_API_KEY" in content
    assert "mosquitto_pub" in content


def test_device_page_with_data(alice, device, api_key):
    send(device, api_key, {"temperature": 22.4}, units={"temperature": "°C"})
    send(device, api_key, {"humidity": 41}, protocol="mqtt")
    content = alice.get(url("device_detail", device)).content.decode()
    assert "Latest readings" in content
    assert "Send the first reading" not in content
    assert "wire--http" in content and "wire--mqtt" in content
    assert '<option value="humidity">' in content
    assert '<option value="temperature">' in content
    assert "chart.umd.min.js" in content
    assert reverse("api-readings-latest", args=[device.pk]) in content


def test_device_page_of_other_user_is_404(bob, device):
    response = bob.get(url("device_detail", device))
    assert response.status_code == 404
    assert b"Page not found" in response.content


def test_edit_device(alice, device):
    response = alice.post(url("device_edit", device), {"name": "Renamed", "location": "Lab"})
    assert response.status_code == 302
    device.refresh_from_db()
    assert (device.name, device.location) == ("Renamed", "Lab")


def test_rotate_key_confirms_then_shows_new_key(alice, device, api_key):
    assert b"stops working immediately" in alice.get(url("device_rotate_key", device)).content
    response = alice.post(url("device_rotate_key", device), follow=True)
    content = response.content.decode()
    new_key = content.split('<code id="api-key">')[1].split("</code>")[0]
    device.refresh_from_db()
    assert device.check_api_key(new_key)
    assert not device.check_api_key(api_key)


def test_toggle_active(alice, device):
    alice.post(url("device_toggle", device))
    device.refresh_from_db()
    assert device.is_active is False
    assert b"Activate" in alice.get(url("device_detail", device)).content
    alice.post(url("device_toggle", device))
    device.refresh_from_db()
    assert device.is_active is True


def test_toggle_active_requires_post(alice, device):
    assert alice.get(url("device_toggle", device)).status_code == 405


def test_delete_device_after_confirmation(alice, device):
    assert b"cannot be undone" in alice.get(url("device_delete", device)).content
    assert Device.objects.filter(pk=device.pk).exists()
    response = alice.post(url("device_delete", device))
    assert response.status_code == 302
    assert not Device.objects.filter(pk=device.pk).exists()


@pytest.mark.parametrize(
    ("name", "method"),
    [
        ("device_edit", "post"),
        ("device_rotate_key", "post"),
        ("device_toggle", "post"),
        ("device_delete", "post"),
    ],
)
def test_other_user_cannot_change_device(bob, device, api_key, name, method):
    response = getattr(bob, method)(url(name, device), {"name": "Hijacked"})
    assert response.status_code == 404
    device.refresh_from_db()
    assert device.name == "Greenhouse sensor"
    assert device.is_active
    assert device.check_api_key(api_key)


# --- Chart data -------------------------------------------------------------


def test_chart_data(alice, device, api_key):
    send(device, api_key, {"temperature": 20}, units={"temperature": "°C"})
    send(device, api_key, {"temperature": 22})
    response = alice.get(url("chart_data", device), {"metric": "temperature", "range": "1h"})
    assert response.status_code == 200
    data = response.json()
    assert data["unit"] == ""  # the newest reading had no unit
    assert data["end"] - data["start"] == 3600 * 1000
    assert len(data["points"]) >= 1
    assert all(data["start"] <= x <= data["end"] for x, _ in data["points"])


def test_chart_data_buckets_long_ranges(alice, device, api_key):
    for value in range(5):
        send(device, api_key, {"t": value})
    data = alice.get(url("chart_data", device), {"metric": "t", "range": "7d"}).json()
    # Five readings within seconds fall into one 7 d / 500 bucket: their average.
    assert [y for _, y in data["points"]] == [2.0]


def test_chart_data_bad_range(alice, device):
    response = alice.get(url("chart_data", device), {"metric": "t", "range": "1y"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_range"


def test_chart_data_of_other_user_is_404(bob, device):
    assert bob.get(url("chart_data", device), {"metric": "t"}).status_code == 404


# --- Template filters -------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [(22.4, "22.4"), (41.0, "41"), (0.125, "0.125"), (1 / 3, "0.333"), (-0.0001, "0"), (None, "")],
)
def test_reading_filter(value, expected):
    from dashboard.templatetags.dashboard_tags import reading

    assert reading(value) == expected


def test_ago_filter():
    from datetime import timedelta

    from django.utils import timezone

    from dashboard.templatetags.dashboard_tags import ago

    assert ago(timezone.now() - timedelta(seconds=20)) == "just now"
    # timesince() joins number and unit with a non-breaking space.
    assert ago(timezone.now() - timedelta(minutes=5, seconds=10)) == "5\xa0minutes ago"
    assert ago(timezone.now() - timedelta(hours=1, minutes=2)) == "1\xa0hour ago"


def test_barcode_is_deterministic_svg(device):
    from dashboard.templatetags.dashboard_tags import barcode

    svg = barcode(device.pk)
    assert svg.startswith('<svg class="barcode"') and 'aria-hidden="true"' in svg
    assert svg.count("<rect") == 32  # one bar per hex digit of the UUID
    assert barcode(device.pk) == svg
