"""Simulate an IoT device that sends random-walk sensor readings.

The simulated device talks to the platform directly over IP (no gateway),
like a real Wi-Fi or Ethernet sensor, using HTTP or MQTT.

    # HTTP, one reading every 5 seconds until Ctrl+C
    uv run python scripts/simulate_device.py --protocol http --device-id ID --api-key KEY

    # MQTT, every 2 seconds, 10 messages. The broker's device account comes
    # from MQTT_DEVICE_USERNAME / MQTT_DEVICE_PASSWORD (or the options below).
    uv run --env-file .env python scripts/simulate_device.py --protocol mqtt \\
        --device-id ID --api-key KEY --interval 2 --count 10

Uses only paho-mqtt and the Python standard library.
"""

import argparse
import json
import os
import random
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime

import paho.mqtt.client as mqtt

# name -> (start value, largest step per reading, lowest, highest, unit)
SENSORS = {
    "temperature": (21.0, 0.3, -10.0, 45.0, "°C"),
    "humidity": (45.0, 1.5, 5.0, 95.0, "%"),
    "pressure": (1013.0, 0.8, 950.0, 1050.0, "hPa"),
}


class RandomWalk:
    """A value that moves a small random step each time, within limits."""

    def __init__(self, start, step, low, high):
        self.value, self.step, self.low, self.high = start, step, low, high

    def next(self):
        self.value = min(
            self.high, max(self.low, self.value + random.uniform(-self.step, self.step))
        )
        return round(self.value, 2)


def make_payload(walks):
    """One telemetry message in the platform's format."""
    return {
        "timestamp": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "readings": {name: walk.next() for name, walk in walks.items()},
        "units": {name: SENSORS[name][4] for name in walks},
    }


def send_http(base_url, device_id, api_key, payload):
    """POST one message. Returns (HTTP status, response JSON or text)."""
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/api/v1/devices/{device_id}/telemetry/",
        data=json.dumps(payload).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "X-API-Key": api_key},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        body = error.read().decode(errors="replace")
        try:
            return error.code, json.loads(body)
        except ValueError:
            return error.code, body


class MqttSender:
    """A connected MQTT client that publishes telemetry with QoS 1."""

    def __init__(self, host, port, username, password):
        self.answered = threading.Event()  # set when the broker replies to CONNECT
        self.refused = None
        self.client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"simulator-{uuid.uuid4().hex[:8]}",
            protocol=mqtt.MQTTv311,
        )
        self.client.username_pw_set(username, password)
        self.client.on_connect = self._on_connect
        self.client.connect(host, port, keepalive=60)
        self.client.loop_start()
        if not self.answered.wait(timeout=10) or self.refused:
            self.close()
            raise ConnectionError(self.refused or f"No answer from the broker at {host}:{port}.")

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            self.refused = (
                f"The broker refused the connection ({reason_code}). Check the broker "
                "username and password (MQTT_DEVICE_USERNAME / MQTT_DEVICE_PASSWORD)."
            )
        self.answered.set()

    def send(self, device_id, api_key, payload):
        """Publish one message (the API key travels inside the JSON).

        Returns True once the broker acknowledged it (PUBACK). The platform
        validates it afterwards; rejected messages appear in the listener's log.
        """
        message = json.dumps({**payload, "api_key": api_key})
        info = self.client.publish(f"iot/devices/{device_id}/telemetry", message, qos=1)
        info.wait_for_publish(timeout=10)
        return info.is_published()

    def close(self):
        self.client.disconnect()
        self.client.loop_stop()


def describe(payload):
    return " ".join(f"{name}={value}" for name, value in payload["readings"].items())


def main():
    parser = argparse.ArgumentParser(description="Send random-walk readings over HTTP or MQTT.")
    parser.add_argument("--protocol", choices=["http", "mqtt"], required=True)
    parser.add_argument("--device-id", required=True)
    parser.add_argument("--api-key", required=True)
    parser.add_argument("--interval", type=float, default=5.0, help="seconds between messages")
    parser.add_argument("--count", type=int, default=0, help="messages to send (0 = until Ctrl+C)")
    parser.add_argument("--base-url", default="http://localhost:8000", help="for HTTP")
    parser.add_argument("--mqtt-host", default="localhost")
    parser.add_argument("--mqtt-port", type=int, default=1883)
    parser.add_argument("--mqtt-username", default=os.environ.get("MQTT_DEVICE_USERNAME", "device"))
    parser.add_argument("--mqtt-password", default=os.environ.get("MQTT_DEVICE_PASSWORD"))
    args = parser.parse_args()

    walks = {name: RandomWalk(*spec[:4]) for name, spec in SENSORS.items()}
    sender = None
    if args.protocol == "mqtt":
        if not args.mqtt_password:
            parser.error("set --mqtt-password or the MQTT_DEVICE_PASSWORD environment variable")
        try:
            sender = MqttSender(
                args.mqtt_host, args.mqtt_port, args.mqtt_username, args.mqtt_password
            )
        except (ConnectionError, OSError) as error:
            sys.exit(f"Cannot connect to the MQTT broker: {error}")
        print(f"Connected to mqtt://{args.mqtt_host}:{args.mqtt_port} as {args.mqtt_username}")

    sent = 0
    try:
        while args.count == 0 or sent < args.count:
            payload = make_payload(walks)
            clock = datetime.now().strftime("%H:%M:%S")
            if sender:
                ok = sender.send(args.device_id, args.api_key, payload)
                result = (
                    "published (QoS 1 acknowledged)" if ok else "NOT acknowledged by the broker"
                )
                print(f"{clock} MQTT {result}: {describe(payload)}")
            else:
                status, body = send_http(args.base_url, args.device_id, args.api_key, payload)
                if status == 201:
                    stored = body["readings_stored"]
                    print(f"{clock} HTTP 201 stored {stored} readings: {describe(payload)}")
                else:
                    error = body.get("error", {}) if isinstance(body, dict) else {}
                    code, message = error.get("code", ""), error.get("message", body)
                    print(f"{clock} HTTP {status} {code}: {message}")
            sent += 1
            if args.count == 0 or sent < args.count:
                time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nStopped.")
    except urllib.error.URLError as error:
        sys.exit(f"Cannot reach the platform at {args.base_url}: {error.reason}")
    finally:
        if sender:
            sender.close()


if __name__ == "__main__":
    main()
