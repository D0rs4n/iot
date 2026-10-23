"""Device API keys and online status."""

from datetime import timedelta

from django.contrib.admin.sites import site
from django.utils import timezone

from devices.models import API_KEY_PREFIX, Device, hash_api_key
from devices.services import register_device, rotate_api_key
from telemetry.models import Reading, TelemetryMessage


def test_registration_returns_prefixed_key_and_stores_only_its_hash(user):
    device, api_key = register_device(user, "Weather station")
    device.refresh_from_db()
    assert api_key.startswith(API_KEY_PREFIX)
    assert len(api_key) > 40
    assert device.api_key_hash == hash_api_key(api_key)
    assert api_key not in device.api_key_hash
    assert device.api_key_prefix == api_key[: len(device.api_key_prefix)]


def test_each_device_gets_a_different_key(user):
    _, first = register_device(user, "One")
    _, second = register_device(user, "Two")
    assert first != second


def test_check_api_key(device, api_key):
    assert device.check_api_key(api_key)
    assert not device.check_api_key(api_key + "x")
    assert not device.check_api_key("")


def test_rotation_invalidates_old_key(device, api_key):
    new_key = rotate_api_key(device)
    device.refresh_from_db()
    assert new_key != api_key
    assert device.check_api_key(new_key)
    assert not device.check_api_key(api_key)


def test_status_never_seen_online_offline(device, settings):
    assert device.status == Device.Status.NEVER_SEEN
    device.last_seen_at = timezone.now() - timedelta(seconds=30)
    assert device.status == Device.Status.ONLINE
    device.last_seen_at = timezone.now() - settings.DEVICE_ONLINE_WINDOW - timedelta(seconds=1)
    assert device.status == Device.Status.OFFLINE
    assert device.status_label == "Offline"


def test_all_models_are_in_the_admin():
    from accounts.models import User

    for model in (User, Device, TelemetryMessage, Reading):
        assert site.is_registered(model)


def test_admin_pages_load(admin_client, device):
    for url in (
        "/admin/devices/device/",
        f"/admin/devices/device/{device.pk}/change/",
        "/admin/telemetry/telemetrymessage/",
        "/admin/telemetry/reading/",
        "/admin/accounts/user/",
    ):
        assert admin_client.get(url).status_code == 200, url


def test_admin_add_device_generates_key(admin_client, admin_user):
    response = admin_client.post(
        "/admin/devices/device/add/",
        {"owner": admin_user.pk, "name": "Admin device", "is_active": "on"},
        follow=True,
    )
    assert response.status_code == 200
    device = Device.objects.get(name="Admin device")
    assert len(device.api_key_hash) == 64
    assert b"shown only once" in response.content
