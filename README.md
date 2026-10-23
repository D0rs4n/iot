# IoT platform

A lightweight IoT platform for an IoT course assignment. Register devices, send them sensor data
over **HTTP** or **MQTT** (simulated with Postman, curl or the included simulator), and get the
stored data back through a REST API and a web dashboard with a live chart.

![Device page with live chart](docs/screenshots/chart-24h.png)

**Features**

- Accounts with username and password (Django auth).
- Device registry: each device gets its own API key (`dk_…`), shown once and stored only as a hash.
- Two ingestion protocols, HTTP and MQTT, sharing one validation and storage pipeline.
- REST API for readings, latest values, statistics, the raw message log and CSV export.
- Dashboard with device status (online, offline, never seen), latest values and a live chart.
- One-command Docker setup: Django + gunicorn, PostgreSQL, Mosquitto broker, MQTT listener.

## Setup

### Docker (recommended)

```bash
git clone https://github.com/D0rs4n/iot.git
cd iot
docker compose up --build -d
docker compose exec web python manage.py seed_demo    # optional: demo user, 2 devices, 24 h of data
```

- Dashboard: <http://localhost:8000> (demo login `demo` / `iot-demo-2026`)
- REST API: <http://localhost:8000/api/v1/>
- MQTT broker: `mqtt://localhost:1883`

It runs from a fresh clone with the defaults in `.env.example`. To use your own passwords and secret
key, `cp .env.example .env`, edit `.env`, and run `docker compose up --build -d` again. Stop with
`docker compose down` (add `-v` to delete the data).

### Local development

Needs [uv](https://docs.astral.sh/uv/); the app uses SQLite locally.

```bash
uv sync
cp .env.example .env
uv run --env-file .env python manage.py migrate
uv run --env-file .env python manage.py runserver
```

For MQTT, in a second terminal, start the broker and the listener:

```bash
docker compose up -d mosquitto
uv run --env-file .env python manage.py run_mqtt_listener
```

## Register a device

1. Open <http://localhost:8000>, sign up (or log in), and select **Register device**.
2. Give it a name (and optionally a location), then select **Register device**.
3. The next page shows the device's **API key once**, with ready-to-run curl, mosquitto_pub and
   Postman examples for that device. Copy the key now; only a hash of it is stored. If you lose it,
   use **Rotate key** on the device page.

![API key page](docs/screenshots/api-key.png)

Or with the API (HTTP Basic auth with your username and password):

```bash
curl -s -X POST http://localhost:8000/api/v1/auth/register/ \
  -H "Content-Type: application/json" -d '{"username": "alice", "password": "correct-horse-battery-staple"}'

curl -s -u alice:correct-horse-battery-staple -X POST http://localhost:8000/api/v1/devices/ \
  -H "Content-Type: application/json" -d '{"name": "Greenhouse sensor"}'
# the response contains "id" (the device ID) and "api_key"
```

## Send data

Set these from the registration step:

```bash
DEVICE_ID=<device id>
API_KEY=<api key>
```

**HTTP:** the device authenticates with the `X-API-Key` header.

```bash
curl -s -X POST http://localhost:8000/api/v1/devices/$DEVICE_ID/telemetry/ \
  -H "Content-Type: application/json" -H "X-API-Key: $API_KEY" \
  -d '{"readings": {"temperature": 22.4, "humidity": 41}, "units": {"temperature": "°C", "humidity": "%"}}'
```

**MQTT:** publish to `iot/devices/<device id>/telemetry` with the broker's device account. MQTT has
no headers, so the API key goes inside the JSON.

```bash
docker compose exec mosquitto mosquitto_pub -h localhost -q 1 \
  -u device -P change-me-device-password \
  -t "iot/devices/$DEVICE_ID/telemetry" \
  -m '{"api_key": "'"$API_KEY"'", "readings": {"temperature": 22.9, "humidity": 40}}'
```

**Simulator:** sends random-walk readings every few seconds.

```bash
uv run python scripts/simulate_device.py --protocol http --device-id $DEVICE_ID --api-key $API_KEY
uv run --env-file .env.example python scripts/simulate_device.py --protocol mqtt --device-id $DEVICE_ID --api-key $API_KEY
```

**Postman (MQTT):** create an MQTT request to `mqtt://localhost:1883` with username `device` and
password `change-me-device-password`, then publish the JSON above (with `api_key`) to the device's
topic.

### Payload

The same JSON for HTTP and MQTT (MQTT adds `"api_key"`):

```json
{"timestamp": "2026-10-23T14:05:00Z",
 "readings": {"temperature": 22.4, "humidity": 41},
 "units": {"temperature": "°C", "humidity": "%"}}
```

- `timestamp`: optional, ISO 8601 with a timezone, at most 5 minutes in the future (defaults to the
  time it was received).
- `readings`: 1 to 32 metrics; names are letters, digits, `_`, `.`, `-` (up to 64); values are
  numbers (no booleans, strings, NaN or Infinity).
- `units`: optional, text up to 32 characters per metric.
- At most 16 KB in total.

## API endpoints

Base URL `http://localhost:8000/api/v1`. Users authenticate with HTTP Basic (or the browser
session); devices only with the `X-API-Key` header.

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/auth/register/` | none | Create a user: `{"username", "password"}` |
| GET | `/auth/me/` | user | The current user |
| GET | `/devices/` | user | List your devices |
| POST | `/devices/` | user | Register a device: `{"name", "description", "location"}`; returns the API key once |
| GET | `/devices/{id}/` | user | One device, with its status |
| PATCH | `/devices/{id}/` | user | Change `name`, `description`, `location` or `is_active` |
| DELETE | `/devices/{id}/` | user | Delete a device and its data |
| POST | `/devices/{id}/rotate-key/` | user | New API key; the old one stops working |
| POST | `/devices/{id}/telemetry/` | API key | Send readings (see [Payload](#payload)) |
| GET | `/devices/{id}/readings/` | user | Readings, newest first; `?metric=&from=&to=&limit=&offset=` |
| GET | `/devices/{id}/readings/latest/` | user | The latest value of each metric |
| GET | `/devices/{id}/readings/stats/` | user | Count, min, max, avg, first and last timestamp; `?metric=&from=&to=` |
| GET | `/devices/{id}/readings/export/` | user | Readings as CSV; `?metric=&from=&to=` |
| GET | `/devices/{id}/messages/` | user | Raw message log, including the protocol (http or mqtt) |

`from` and `to` are ISO 8601 times (UTC if no timezone is given). Lists are paginated with `limit`
(default 100, at most 1000) and `offset`.

**Status codes:** `200`/`201`/`204` success; `400` invalid input (with details per field); `401`
missing or wrong credentials (for telemetry, an unknown device and a wrong key give the same
answer); `403` the device is deactivated; `404` not found, including other users' devices; `413`
telemetry over 16 KB.

Every error has the same shape:

```json
{"error": {"code": "invalid_payload", "message": "The payload is invalid. See details for each field.",
           "details": {"readings.temperature": ["Must be a number (true, false, strings and null are not allowed)."]}}}
```

## Tests

```bash
uv run pytest            # unit and API tests
uv run ruff check .      # lint
uv run --env-file .env.example python scripts/smoke_test.py   # end-to-end, with the Docker stack running
```

## Screenshots

**Dashboard:** devices with status, last protocol and latest values.

![Dashboard](docs/screenshots/dashboard.png)

**Device page:** latest readings, live chart and message log.

![Device page](docs/screenshots/device.png)

| Device without data | Phone width |
|---|---|
| ![Device without data](docs/screenshots/device-empty.png) | ![Dashboard on a phone](docs/screenshots/dashboard-mobile.png) |

**Source code:** <https://github.com/D0rs4n/iot>
