"""End-to-end smoke test against a running platform (e.g. the Docker stack).

    docker compose up --build -d
    uv run --env-file .env.example python scripts/smoke_test.py

It goes through the whole system from the outside, like a user plus a device:
register a user, register a device, send telemetry over HTTP, send telemetry
over MQTT, then read the stored data back through the REST API. Prints one
line per check and exits with status 1 if any check fails. The test device is
deleted at the end; the test user stays (the API has no endpoint to delete
users).
"""

import argparse
import base64
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request

from simulate_device import SENSORS, MqttSender, RandomWalk, make_payload, send_http

failures = 0


def check(description, condition, detail=""):
    global failures
    print(f"{'PASS' if condition else 'FAIL'}  {description}{f'  ({detail})' if detail else ''}")
    if not condition:
        failures += 1
    return condition


class Api:
    """Tiny JSON client for the REST API with HTTP Basic auth."""

    def __init__(self, base_url, username=None, password=None):
        self.base_url = base_url.rstrip("/")
        self.auth = None
        if username:
            token = base64.b64encode(f"{username}:{password}".encode()).decode()
            self.auth = f"Basic {token}"

    def call(self, method, path, body=None):
        request = urllib.request.Request(
            self.base_url + path,
            data=json.dumps(body).encode() if body is not None else None,
            method=method,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
        )
        if self.auth:
            request.add_header("Authorization", self.auth)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                raw = response.read()
                return response.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as error:
            raw = error.read()
            try:
                return error.code, json.loads(raw)
            except ValueError:
                return error.code, raw.decode(errors="replace")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--mqtt-host", default="localhost")
    parser.add_argument("--mqtt-port", type=int, default=1883)
    args = parser.parse_args()

    mqtt_username = os.environ.get("MQTT_DEVICE_USERNAME", "device")
    mqtt_password = os.environ.get("MQTT_DEVICE_PASSWORD")
    if not mqtt_password:
        sys.exit("Set MQTT_DEVICE_PASSWORD, e.g. run with: uv run --env-file .env.example ...")

    status, body = Api(args.base_url).call("GET", "/healthz/")
    check("platform is up (GET /healthz/)", status == 200, f"HTTP {status}")

    # 1. A user signs up and registers a device (requirement 1).
    username, password = f"smoke-{secrets.token_hex(4)}", secrets.token_urlsafe(16)
    status, body = Api(args.base_url).call(
        "POST", "/api/v1/auth/register/", {"username": username, "password": password}
    )
    check("register user (POST /auth/register/)", status == 201, f"HTTP {status}")
    api = Api(args.base_url, username, password)
    status, device = api.call("POST", "/api/v1/devices/", {"name": "Smoke test device"})
    if not check("register device (POST /devices/)", status == 201 and "api_key" in device):
        sys.exit(1)
    device_id, api_key = device["id"], device["api_key"]
    print(f"      device {device_id}")

    # 2 and 4. The device sends data over HTTP and over MQTT.
    walks = {name: RandomWalk(*spec[:4]) for name, spec in SENSORS.items()}
    status, body = send_http(args.base_url, device_id, api_key, make_payload(walks))
    check("send telemetry over HTTP", status == 201, f"HTTP {status}: {body}")

    sender = MqttSender(args.mqtt_host, args.mqtt_port, mqtt_username, mqtt_password)
    published = sender.send(device_id, api_key, make_payload(walks))
    sender.close()
    check("send telemetry over MQTT (QoS 1 acknowledged by the broker)", published)

    status, body = send_http(args.base_url, device_id, "dk_wrong-key", make_payload(walks))
    check("wrong API key is rejected with 401", status == 401, f"HTTP {status}")

    # 3. Read the stored data back. The MQTT message takes a moment to pass
    #    through the broker and the listener, so wait for it.
    protocols = set()
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        status, body = api.call("GET", f"/api/v1/devices/{device_id}/messages/")
        protocols = {message["protocol"] for message in body.get("results", [])}
        if protocols == {"http", "mqtt"}:
            break
        time.sleep(0.5)
    check(
        "both messages stored, one per protocol (GET /messages/)",
        protocols == {"http", "mqtt"},
        f"protocols seen: {sorted(protocols)}",
    )

    status, body = api.call("GET", f"/api/v1/devices/{device_id}/readings/")
    check(
        "readings stored (GET /readings/)",
        status == 200 and body["count"] == 2 * len(SENSORS),
        f"{body.get('count')} readings",
    )

    status, body = api.call("GET", f"/api/v1/devices/{device_id}/readings/latest/")
    latest = {reading["metric"] for reading in body.get("readings", [])}
    check(
        "latest value per metric (GET /readings/latest/)",
        latest == set(SENSORS),
        f"status {body.get('status')}, last protocol {body.get('last_protocol')}",
    )

    status, body = api.call(
        "GET", f"/api/v1/devices/{device_id}/readings/stats/?metric=temperature"
    )
    stats = body.get("metrics", [{}])[0] if status == 200 and body.get("metrics") else {}
    check(
        "statistics (GET /readings/stats/)",
        stats.get("count") == 2,
        f"temperature count={stats.get('count')} min={stats.get('min')} max={stats.get('max')}",
    )

    status, _ = api.call("DELETE", f"/api/v1/devices/{device_id}/")
    check("clean up: delete the test device", status == 204, f"HTTP {status}")

    print(f"\n{'All checks passed.' if not failures else f'{failures} check(s) failed.'}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
