"""Every HTTP endpoint, its status codes, the error format, and owner isolation."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from rest_framework.test import APIClient

from devices.models import Device
from telemetry.models import Reading, TelemetryMessage
from tests.conftest import PASSWORD, basic_auth

API = "/api/v1"


def telemetry_url(device_id, slash=True):
    return f"{API}/devices/{device_id}/telemetry" + ("/" if slash else "")


def send(client, device_id, api_key, payload, **kwargs):
    """POST telemetry the way a device does."""
    headers = {"HTTP_X_API_KEY": api_key} if api_key is not None else {}
    body = payload if isinstance(payload, bytes) else json.dumps(payload)
    return client.post(
        telemetry_url(device_id, **kwargs), body, content_type="application/json", **headers
    )


def assert_error(response, status, code):
    """Every error uses {"error": {"code", "message", "details"}}."""
    assert response.status_code == status, response.content
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "details"}
    assert body["error"]["code"] == code
    assert body["error"]["message"]
    return body["error"]


def store_readings(device, api_key, values, metric="temperature", start=None):
    """Store one reading per value, one minute apart, oldest first."""
    start = start or datetime.now(UTC) - timedelta(minutes=len(values))
    client = APIClient()
    for i, value in enumerate(values):
        timestamp = (start + timedelta(minutes=i)).isoformat()
        payload = {"timestamp": timestamp, "readings": {metric: value}, "units": {metric: "°C"}}
        assert send(client, device.pk, api_key, payload).status_code == 201
    return start


# --- POST /devices/{id}/telemetry/ -----------------------------------------


def test_telemetry_created(api_client, device, api_key):
    response = send(api_client, device.pk, api_key, {"readings": {"temperature": 21.5}})
    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"message_id", "readings_stored", "received_at"}
    assert body["readings_stored"] == 1
    assert TelemetryMessage.objects.get().pk == body["message_id"]


def test_telemetry_trailing_slash_is_optional(api_client, device, api_key):
    response = send(api_client, device.pk, api_key, {"readings": {"t": 1}}, slash=False)
    assert response.status_code == 201


def test_telemetry_invalid_payload_400_with_details(api_client, device, api_key):
    response = send(api_client, device.pk, api_key, {"readings": {"t": True, "bad name": 1}})
    error = assert_error(response, 400, "invalid_payload")
    assert set(error["details"]) == {"readings.t", "readings.bad name"}


def test_telemetry_invalid_json_400(api_client, device, api_key):
    assert_error(send(api_client, device.pk, api_key, b"{oops"), 400, "invalid_payload")


def test_telemetry_nan_400(api_client, device, api_key):
    response = send(api_client, device.pk, api_key, b'{"readings": {"t": NaN}}')
    assert_error(response, 400, "invalid_payload")


def test_telemetry_unknown_device_and_wrong_key_get_identical_401(api_client, device, api_key):
    payload = {"readings": {"t": 1}}
    wrong_key = send(api_client, device.pk, "dk_wrong", payload)
    unknown = send(api_client, "8c6f1f8e-8f0e-4a59-9d2f-0d3c1e7a5b11", api_key, payload)
    malformed = send(api_client, "not-a-uuid", api_key, payload)
    assert_error(wrong_key, 401, "invalid_credentials")
    assert wrong_key.json() == unknown.json() == malformed.json()
    assert unknown.status_code == malformed.status_code == 401


def test_telemetry_missing_key_401(api_client, device):
    response = send(api_client, device.pk, None, {"readings": {"t": 1}})
    assert_error(response, 401, "invalid_credentials")


def test_telemetry_ignores_basic_auth_of_the_owner(api_client, device):
    """Devices never use their owner's password."""
    api_client.credentials(HTTP_AUTHORIZATION=basic_auth("alice"))
    response = send(api_client, device.pk, None, {"readings": {"t": 1}})
    assert_error(response, 401, "invalid_credentials")


def test_telemetry_inactive_device_403(api_client, device, api_key):
    Device.objects.filter(pk=device.pk).update(is_active=False)
    response = send(api_client, device.pk, api_key, {"readings": {"t": 1}})
    assert_error(response, 403, "device_inactive")


def test_telemetry_too_large_413(api_client, device, api_key):
    payload = {"readings": {"t": 1}, "units": {"t": "x" * 20_000}}
    assert_error(send(api_client, device.pk, api_key, payload), 413, "payload_too_large")


def test_telemetry_needs_no_csrf_token(device, api_key):
    client = APIClient(enforce_csrf_checks=True)
    assert send(client, device.pk, api_key, {"readings": {"t": 1}}).status_code == 201


def test_telemetry_get_not_allowed(api_client, device):
    assert_error(api_client.get(telemetry_url(device.pk)), 405, "method_not_allowed")


def test_telemetry_rotated_key(api_client, alice_api, device, api_key):
    new_key = alice_api.post(f"{API}/devices/{device.pk}/rotate-key/").json()["api_key"]
    assert send(api_client, device.pk, api_key, {"readings": {"t": 1}}).status_code == 401
    assert send(api_client, device.pk, new_key, {"readings": {"t": 1}}).status_code == 201


# --- /auth/ -----------------------------------------------------------------


def test_register_user(api_client, db):
    response = api_client.post(
        f"{API}/auth/register/", {"username": "carol", "password": PASSWORD}, format="json"
    )
    assert response.status_code == 201
    assert response.json()["username"] == "carol"
    assert "password" not in response.json()


def test_register_duplicate_username_400(api_client, user):
    response = api_client.post(
        f"{API}/auth/register/", {"username": "alice", "password": PASSWORD}, format="json"
    )
    assert "username" in assert_error(response, 400, "validation_error")["details"]


def test_register_weak_password_400(api_client, db):
    response = api_client.post(
        f"{API}/auth/register/", {"username": "carol", "password": "123"}, format="json"
    )
    assert "password" in assert_error(response, 400, "validation_error")["details"]


def test_register_missing_fields_400(api_client, db):
    response = api_client.post(f"{API}/auth/register/", {}, format="json")
    details = assert_error(response, 400, "validation_error")["details"]
    assert {"username", "password"} <= set(details)


def test_register_malformed_json_400(api_client, db):
    response = api_client.post(f"{API}/auth/register/", "{", content_type="application/json")
    assert_error(response, 400, "parse_error")


def test_me_with_basic_auth(alice_api, device):
    response = alice_api.get(f"{API}/auth/me/")
    assert response.status_code == 200
    assert response.json()["username"] == "alice"
    assert response.json()["device_count"] == 1


def test_me_with_session(client, user):
    client.force_login(user)
    assert client.get(f"{API}/auth/me/").json()["username"] == "alice"


def test_me_without_credentials_401(api_client, db):
    response = api_client.get(f"{API}/auth/me/")
    assert_error(response, 401, "not_authenticated")
    assert response["WWW-Authenticate"].startswith("Basic")


def test_me_with_wrong_password_401(api_client, user):
    api_client.credentials(HTTP_AUTHORIZATION=basic_auth("alice", "wrong-password"))
    assert_error(api_client.get(f"{API}/auth/me/"), 401, "authentication_failed")


# --- /devices/ --------------------------------------------------------------


def test_register_device_returns_key_once(alice_api, user):
    response = alice_api.post(
        f"{API}/devices/", {"name": "Boiler room", "location": "Basement"}, format="json"
    )
    assert response.status_code == 201
    body = response.json()
    assert body["api_key"].startswith("dk_")
    assert body["api_key"].startswith(body["api_key_prefix"])
    assert body["status"] == "never_seen"
    assert response["Location"] == f"{API}/devices/{body['id']}/"

    # The key is never shown again.
    assert "api_key" not in alice_api.get(f"{API}/devices/{body['id']}/").json()
    assert all("api_key" not in d for d in alice_api.get(f"{API}/devices/").json())


def test_register_device_requires_name(alice_api, user):
    response = alice_api.post(f"{API}/devices/", {"location": "Basement"}, format="json")
    assert "name" in assert_error(response, 400, "validation_error")["details"]


def test_devices_require_authentication(api_client, db):
    assert_error(api_client.get(f"{API}/devices/"), 401, "not_authenticated")
    assert_error(api_client.post(f"{API}/devices/", {"name": "x"}), 401, "not_authenticated")


def test_list_devices(alice_api, device):
    response = alice_api.get(f"{API}/devices/")
    assert response.status_code == 200
    assert [d["id"] for d in response.json()] == [str(device.pk)]


def test_get_device(alice_api, device):
    response = alice_api.get(f"{API}/devices/{device.pk}/")
    assert response.status_code == 200
    assert response.json()["name"] == "Greenhouse sensor"


def test_patch_device(alice_api, device):
    response = alice_api.patch(
        f"{API}/devices/{device.pk}/", {"name": "Renamed", "is_active": False}, format="json"
    )
    assert response.status_code == 200
    device.refresh_from_db()
    assert device.name == "Renamed"
    assert device.is_active is False


def test_patch_device_cannot_change_read_only_fields(alice_api, device):
    original_prefix = device.api_key_prefix
    alice_api.patch(
        f"{API}/devices/{device.pk}/", {"api_key_prefix": "dk_hacked", "id": "x"}, format="json"
    )
    device.refresh_from_db()
    assert device.api_key_prefix == original_prefix


def test_patch_device_invalid_400(alice_api, device):
    response = alice_api.patch(f"{API}/devices/{device.pk}/", {"name": ""}, format="json")
    assert_error(response, 400, "validation_error")


def test_put_device_not_allowed(alice_api, device):
    response = alice_api.put(f"{API}/devices/{device.pk}/", {"name": "x"}, format="json")
    assert_error(response, 405, "method_not_allowed")


def test_delete_device(alice_api, device, api_key):
    store_readings(device, api_key, [1, 2])
    assert alice_api.delete(f"{API}/devices/{device.pk}/").status_code == 204
    assert not Device.objects.exists()
    assert not Reading.objects.exists()


def test_rotate_key(alice_api, device, api_key):
    response = alice_api.post(f"{API}/devices/{device.pk}/rotate-key/")
    assert response.status_code == 200
    new_key = response.json()["api_key"]
    assert new_key != api_key
    device.refresh_from_db()
    assert device.check_api_key(new_key)


def test_unknown_device_404(alice_api, db):
    response = alice_api.get(f"{API}/devices/8c6f1f8e-8f0e-4a59-9d2f-0d3c1e7a5b11/")
    assert_error(response, 404, "not_found")


# --- Readings ---------------------------------------------------------------


def test_readings_newest_first_and_paginated(alice_api, device, api_key):
    store_readings(device, api_key, [10, 11, 12, 13, 14])
    response = alice_api.get(f"{API}/devices/{device.pk}/readings/?limit=2")
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 5
    assert [r["value"] for r in body["results"]] == [14, 13]
    assert body["next"] is not None
    page_two = alice_api.get(f"{API}/devices/{device.pk}/readings/?limit=2&offset=2").json()
    assert [r["value"] for r in page_two["results"]] == [12, 11]
    assert set(body["results"][0]) == {"id", "metric", "value", "unit", "timestamp", "message_id"}


def test_readings_filter_by_metric(alice_api, device, api_key):
    store_readings(device, api_key, [20, 21], metric="temperature")
    store_readings(device, api_key, [40], metric="humidity")
    response = alice_api.get(f"{API}/devices/{device.pk}/readings/?metric=humidity")
    assert [r["value"] for r in response.json()["results"]] == [40]


def test_readings_filter_by_time_range(alice_api, device, api_key):
    start = store_readings(device, api_key, [1, 2, 3, 4])
    since = (start + timedelta(minutes=1)).isoformat().replace("+00:00", "Z")
    until = (start + timedelta(minutes=3)).isoformat().replace("+00:00", "Z")
    response = alice_api.get(f"{API}/devices/{device.pk}/readings/", {"from": since, "to": until})
    assert [r["value"] for r in response.json()["results"]] == [3, 2]


def test_readings_bad_date_400(alice_api, device):
    response = alice_api.get(f"{API}/devices/{device.pk}/readings/?from=yesterday")
    assert "from" in assert_error(response, 400, "validation_error")["details"]


def test_readings_from_after_to_400(alice_api, device):
    response = alice_api.get(
        f"{API}/devices/{device.pk}/readings/",
        {"from": "2026-10-23T12:00:00Z", "to": "2026-10-23T11:00:00Z"},
    )
    assert_error(response, 400, "validation_error")


def test_latest_readings(alice_api, device, api_key):
    store_readings(device, api_key, [20, 21, 22], metric="temperature")
    store_readings(device, api_key, [40, 45], metric="humidity")
    response = alice_api.get(f"{API}/devices/{device.pk}/readings/latest/")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "online"
    assert body["last_protocol"] == "http"
    latest = {r["metric"]: r["value"] for r in body["readings"]}
    assert latest == {"humidity": 45, "temperature": 22}


def test_latest_readings_empty(alice_api, device):
    body = alice_api.get(f"{API}/devices/{device.pk}/readings/latest/").json()
    assert body["readings"] == []
    assert body["status"] == "never_seen"


def test_stats(alice_api, device, api_key):
    start = store_readings(device, api_key, [10, 20, 30], metric="temperature")
    store_readings(device, api_key, [50], metric="humidity")
    response = alice_api.get(f"{API}/devices/{device.pk}/readings/stats/?metric=temperature")
    assert response.status_code == 200
    [stats] = response.json()["metrics"]
    assert stats["metric"] == "temperature"
    assert (stats["count"], stats["min"], stats["max"], stats["avg"]) == (3, 10, 30, 20)
    assert stats["first_timestamp"] == start.isoformat().replace("+00:00", "Z")


def test_stats_all_metrics(alice_api, device, api_key):
    store_readings(device, api_key, [10], metric="temperature")
    store_readings(device, api_key, [50], metric="humidity")
    metrics = alice_api.get(f"{API}/devices/{device.pk}/readings/stats/").json()["metrics"]
    assert [m["metric"] for m in metrics] == ["humidity", "temperature"]


def test_messages_log(alice_api, device, api_key):
    store_readings(device, api_key, [1, 2])
    response = alice_api.get(f"{API}/devices/{device.pk}/messages/")
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 2
    first = body["results"][0]
    assert first["protocol"] == "http"
    assert first["readings_count"] == 1
    assert first["payload"]["readings"] == {"temperature": 2}


# --- Owner isolation --------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/"),
        ("patch", "/"),
        ("delete", "/"),
        ("post", "/rotate-key/"),
        ("get", "/readings/"),
        ("get", "/readings/latest/"),
        ("get", "/readings/stats/"),
        ("get", "/messages/"),
    ],
)
def test_other_users_device_is_404(bob_api, device, method, path):
    response = getattr(bob_api, method)(f"{API}/devices/{device.pk}{path}", {}, format="json")
    assert_error(response, 404, "not_found")
    assert Device.objects.filter(pk=device.pk, name="Greenhouse sensor").exists()


def test_other_users_devices_are_not_listed(bob_api, device):
    assert bob_api.get(f"{API}/devices/").json() == []


# --- Error format everywhere ------------------------------------------------


def test_unknown_api_url_is_json_404(api_client, db):
    response = api_client.get(f"{API}/does-not-exist/")
    assert_error(response, 404, "not_found")


def test_health(client, db):
    assert client.get("/healthz/").json() == {"status": "ok"}


# --- CSV export -------------------------------------------------------------


def read_csv(response):
    import csv
    import io

    content = b"".join(response.streaming_content).decode()
    return list(csv.reader(io.StringIO(content)))


def test_csv_export(alice_api, device, api_key):
    store_readings(device, api_key, [20, 21])
    response = alice_api.get(f"{API}/devices/{device.pk}/readings/export/")
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/csv")
    assert 'filename="greenhouse-sensor-readings.csv"' in response["Content-Disposition"]
    rows = read_csv(response)
    assert rows[0] == ["timestamp", "metric", "value", "unit", "protocol", "message_id"]
    assert [row[2] for row in rows[1:]] == ["20.0", "21.0"]  # oldest first
    assert rows[1][1:5] == ["temperature", "20.0", "°C", "http"]


def test_csv_export_filters_by_metric(alice_api, device, api_key):
    store_readings(device, api_key, [20], metric="temperature")
    store_readings(device, api_key, [40], metric="humidity")
    response = alice_api.get(f"{API}/devices/{device.pk}/readings/export/?metric=humidity")
    assert [row[1] for row in read_csv(response)[1:]] == ["humidity"]


def test_csv_export_neutralises_formulas(api_client, alice_api, device, api_key):
    payload = {"readings": {"t": 1}, "units": {"t": "=HYPERLINK(1)"}}
    assert send(api_client, device.pk, api_key, payload).status_code == 201
    rows = read_csv(alice_api.get(f"{API}/devices/{device.pk}/readings/export/"))
    assert rows[1][3] == "'=HYPERLINK(1)"


def test_csv_export_requires_auth_and_ownership(api_client, bob_api, device):
    url = f"{API}/devices/{device.pk}/readings/export/"
    assert_error(api_client.get(url), 401, "not_authenticated")
    assert_error(bob_api.get(url), 404, "not_found")
