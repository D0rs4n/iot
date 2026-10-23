# IoT platform: report notes

> **Notes for the written report.** This is the long version of the README: requirements,
> design, security trade-offs, the full tool list and the dependency verification results. The
> short, practical guide is the [README](../README.md).


A lightweight IoT platform built for an IoT course assignment. Devices are registered by their
owners, send sensor readings over **HTTP** or **MQTT**, and the data is stored and served back
through a REST API and a web dashboard with a live chart.

![Device page with live strip chart](screenshots/chart-24h.png)

| Assignment requirement | Where it is met |
|---|---|
| 1. Register devices | Web UI "Register device" and `POST /api/v1/devices/`; each device gets its own API key ([API](#6-api-documentation)) |
| 2. Receive sensor data (simulated with Postman) | `POST /api/v1/devices/{id}/telemetry/` and MQTT topic `iot/devices/{id}/telemetry` |
| 3. Retrieve stored data | `GET .../readings/`, `.../readings/latest/`, `.../readings/stats/`, `.../messages/`, CSV export, dashboard |
| 4. At least two application protocols | HTTP and MQTT, both feeding one shared ingestion service ([design](#4-planning-and-design)) |
| List every tool used | [Tools and libraries](#5-tools-and-libraries) |
| Native IP connectivity, no gateway | Devices talk to the platform directly over TCP/IP ([architecture](#2-how-the-platform-fits-into-the-iot-architecture)) |

**Contents:**
1. [Overview](#1-overview)
2. [How the platform fits into the IoT architecture](#2-how-the-platform-fits-into-the-iot-architecture)
3. [Requirements gathering](#3-requirements-gathering)
4. [Planning and design](#4-planning-and-design)
5. [Tools and libraries](#5-tools-and-libraries) (with dependency verification)
6. [API documentation](#6-api-documentation)
7. [Setup](#7-setup)
8. [Testing](#8-testing)
9. [Project structure](#9-project-structure)
10. [Limitations and future work](#10-limitations-and-future-work)
11. [Screenshots and source code](#11-screenshots-and-source-code)

---

## 1. Overview

**Features**

- **Accounts:** sign up, log in and log out with a username and password (Django's built-in auth).
- **Device registry:** register, edit, deactivate/activate and delete devices. Every device gets
  its own random API key (`dk_…`), shown once; only a SHA-256 hash is stored. Keys can be rotated.
- **Two ingestion protocols, one pipeline:** HTTP `POST` with an `X-API-Key` header, or MQTT
  publish via the Mosquitto broker. Both call the same `ingest()` service, so validation and
  storage are identical.
- **Strict validation:** 16 KB limit, strict JSON (no `NaN`/`Infinity`), 1 to 32 metrics with safe
  names, finite numbers only (booleans rejected), timezone-aware timestamps no more than 5 minutes
  in the future, and field-level error details.
- **Storage:** every accepted message is kept as a raw log, and split into normalised readings
  (one row per metric) indexed for time-series queries.
- **REST API:** readings (filtered, paginated), latest value per metric, statistics, raw message
  log, CSV export. One consistent JSON error format.
- **Dashboard:** devices as equipment asset tags with LED status (online / offline / never seen),
  last protocol and latest values; a device page with a strip-chart recorder (1 h / 24 h / 7 d)
  that updates every 5 seconds; ready-to-run curl, mosquitto_pub and Postman examples.
- **Reliable MQTT:** QoS 1, persistent session with a fixed client ID, broker persistence on a
  Docker volume, automatic reconnect with backoff, graceful shutdown.
- **Operations:** one-command Docker stack with health checks, demo data loader, device simulator,
  end-to-end smoke test, and a `purge_readings` retention command.

## 2. How the platform fits into the IoT architecture

The platform covers the classic four-layer IoT model. **Assumption: end devices have native IP
connectivity** (Wi-Fi, Ethernet or cellular), so they reach the platform directly over TCP/IP with
no gateway or protocol translation in between.

| Layer | In this project |
|---|---|
| **Devices / perception** | Sensor devices that measure and send readings. Here they are simulated: Postman, curl, `mosquitto_pub` or `scripts/simulate_device.py`. |
| **Network and transport** | TCP/IP. **HTTP/1.1** to the web server (port 8000). **MQTT 3.1.1** to the **Mosquitto 2.1** broker (port 1883), which authenticates clients, enforces topic ACLs and queues QoS 1 messages. |
| **Platform / middleware** | **Ingestion:** the HTTP view and the MQTT listener process. **Processing:** the shared `ingest()` service (authentication, validation, normalisation). **Storage:** PostgreSQL (SQLite for local development). |
| **Application** | The web dashboard (Django templates, Chart.js) and the REST API for users and scripts. |

```mermaid
flowchart LR
  subgraph perception["Devices / perception"]
    D1["Sensor device<br/>HTTP client"]
    D2["Sensor device<br/>MQTT client"]
  end
  subgraph network["Network and transport (TCP/IP)"]
    HTTP["HTTP/1.1<br/>:8000"]
    BROKER["Mosquitto 2.1 broker<br/>MQTT 3.1.1 :1883"]
  end
  subgraph middleware["Platform / middleware"]
    VIEW["HTTP view<br/>telemetry/api.py"]
    LISTENER["MQTT listener process<br/>run_mqtt_listener"]
    INGEST["Ingestion service<br/>telemetry/services.py"]
    DB[("PostgreSQL 18<br/>SQLite locally")]
  end
  subgraph application["Application"]
    DASH["Web dashboard"]
    REST["REST API"]
  end
  USER(["User: browser or Postman"])
  D1 --> HTTP --> VIEW --> INGEST
  D2 --> BROKER --> LISTENER --> INGEST
  INGEST --> DB
  DB --> DASH
  DB --> REST
  USER --> DASH
  USER --> REST
```

## 3. Requirements gathering

**Brainstorm.** Who uses it? A student or maker with a few sensors, and the devices themselves.
What must happen? A device is registered and gets credentials; it sends readings; the owner sees
them live and can download or query them. What can go wrong? Wrong or leaked keys, malformed or
hostile payloads, a broker or listener restart losing data, one user seeing another user's devices,
clocks that are wrong, devices that go silent.

**Functional requirements**

| ID | Requirement |
|---|---|
| F1 | Users can sign up, log in and log out with a username and password. |
| F2 | Users can register, list, edit, deactivate and delete their own devices. |
| F3 | Each device gets a unique API key, shown once; the owner can rotate it. |
| F4 | Devices can send readings over HTTP. |
| F5 | Devices can send readings over MQTT. |
| F6 | Both protocols accept the same JSON payload and apply the same validation. |
| F7 | Users can retrieve readings (filter by metric and time, paginated), latest values, statistics and the raw message log. |
| F8 | The dashboard shows device status, latest values and a live time-series chart. |
| F9 | Users can export readings as CSV; operators can purge old data. |

**Non-functional requirements**

| ID | Requirement |
|---|---|
| N1 | Security: devices never use the owner's password; keys stored only as hashes; strict owner isolation (another user's device is a 404). |
| N2 | Robustness: invalid input never crashes the system or stores partial data; the listener survives broker restarts. |
| N3 | Reliability: MQTT QoS 1 with a persistent session, so messages sent while the listener restarts are not lost. |
| N4 | Portability: runs with one `docker compose up --build`, on amd64 and arm64. |
| N5 | Maintainability: simple, commented code; one ingestion code path; automated tests; lint clean. |
| N6 | Usability: responsive UI down to phone width, WCAG AA contrast, status not conveyed by colour alone. |
| N7 | Supply chain: every dependency and image pinned and verified by checksum. |

**Assumptions.** Devices have native IP connectivity and can do HTTP or MQTT with JSON. Sensor data
is simulated (Postman, curl, the simulator). Data volume is course-sized (a few devices, readings
every few seconds). The platform runs on a trusted local network or behind HTTPS set up elsewhere.

**Constraints.** Python 3.12 with uv; Django with Django REST framework; Django's built-in auth
only; HTTP and MQTT; PostgreSQL in Docker; no Node.js; hand-written API documentation.

**Out of scope.** TLS termination, per-device broker accounts, CoAP and other protocols, commands
to devices (downlink), alerting, rate limiting, multi-tenant organisations.

**MoSCoW priorities**

| Must | Should | Could | Won't (this time) |
|---|---|---|---|
| Device registry with API keys; HTTP and MQTT ingestion; shared validation; stored data retrievable by API; owner isolation; Docker stack | Live dashboard with chart; key rotation; raw message log; statistics; persistent MQTT sessions; demo data and simulator | CSV export; data retention command; admin site; screenshots | TLS; per-device broker credentials; downlink commands; CoAP; rate limiting |

## 4. Planning and design

### Architecture

Three long-running processes plus the database: the **web** process (gunicorn + Django) serves the
dashboard, the REST API and HTTP ingestion; **Mosquitto** is the MQTT broker; the **MQTT
listener** (`manage.py run_mqtt_listener`) is a separate Django process that subscribes to the
broker. No MQTT client ever runs inside the web process.

Both entry points hand raw input to one function, `telemetry.services.ingest(device_id, api_key,
payload, protocol)`, which owns authentication, validation, normalisation and storage. Neither the
HTTP view nor the MQTT handler contains validation logic.

### Data model

```mermaid
erDiagram
    USER ||--o{ DEVICE : owns
    DEVICE ||--o{ TELEMETRY_MESSAGE : sends
    DEVICE ||--o{ READING : has
    TELEMETRY_MESSAGE ||--|{ READING : "is split into"

    USER {
        bigint id PK
        string username UK
        string password "PBKDF2 hash"
    }
    DEVICE {
        uuid id PK
        bigint owner_id FK
        string name
        text description
        string location "optional"
        string api_key_hash "SHA-256 hex"
        string api_key_prefix "first 10 characters"
        bool is_active
        datetime created_at
        datetime last_seen_at "nullable"
        string last_protocol "http or mqtt"
    }
    TELEMETRY_MESSAGE {
        bigint id PK
        uuid device_id FK
        string protocol "http or mqtt"
        datetime received_at
        datetime device_timestamp "nullable"
        json payload "raw message, no API key"
    }
    READING {
        bigint id PK
        bigint message_id FK
        uuid device_id FK
        string metric
        float value
        string unit "optional"
        datetime timestamp "index (device, metric, timestamp)"
    }
```

- `TelemetryMessage` is the raw log (what arrived, when, how). `Reading` is the normalised time
  series: one row per metric, with the device's timestamp or, if it sent none, the receive time.
- `Reading.device` duplicates `message.device` so every time-series query hits one table and the
  composite index `(device, metric, timestamp)`.
- A device is **online** if `last_seen_at` is within 5 minutes (`DEVICE_ONLINE_WINDOW_SECONDS`).
  All times are stored in UTC (`USE_TZ = True`) and shown in UTC.

### HTTP ingestion flow

```mermaid
sequenceDiagram
    autonumber
    participant D as Device
    participant V as HTTP view
    participant S as ingest()
    participant DB as Database
    D->>V: POST /api/v1/devices/{id}/telemetry/<br/>X-API-Key + JSON body
    V->>S: ingest(id, key, raw body, "http")
    S->>DB: find device by UUID, compare key hash
    alt unknown device or wrong key
        S-->>V: InvalidCredentials
        V-->>D: 401 invalid_credentials (same for both)
    else device deactivated
        S-->>V: DeviceInactive
        V-->>D: 403 device_inactive
    else payload over 16 KB or invalid
        S-->>V: PayloadTooLarge / InvalidPayload + details
        V-->>D: 413 / 400 with field details
    else valid
        S->>DB: insert message + readings, update last_seen (one transaction)
        V-->>D: 201 message_id, readings_stored, received_at
    end
```

### MQTT ingestion flow

```mermaid
sequenceDiagram
    autonumber
    participant D as Device
    participant B as Mosquitto
    participant L as Listener process
    participant H as handle_message()
    participant S as ingest()
    participant DB as Database
    D->>B: CONNECT as "device" (password-file plugin)
    D->>B: PUBLISH QoS 1 iot/devices/{id}/telemetry<br/>JSON with "api_key"
    B->>B: ACL: "device" may only write iot/devices/+/telemetry
    B-->>D: PUBACK
    B->>L: deliver to subscription iot/devices/+/telemetry (QoS 1,<br/>queued in the persistent session while the listener is down)
    L->>H: handle_message(topic, payload)
    H->>H: device ID from topic, decode JSON, pop api_key
    H->>S: ingest(id, key, dict, "mqtt")
    S->>DB: same checks and storage as HTTP
    H-->>L: accepted, or rejected with a reason (logged, then dropped)
    L-->>B: PUBACK after handling (at-least-once)
```

### Validation and processing pipeline

Every message, from either protocol, goes through these steps in `telemetry/services.py`. The first
failing step decides the answer; nothing is stored unless all of them pass.

1. **Authenticate the device.** The ID must be a UUID of an existing device, and the SHA-256 of the
   key must match (`hmac.compare_digest`). Unknown device, malformed ID, missing or wrong key all
   give the same `invalid_credentials` error. Then the device must be active (`device_inactive`).
   *(MQTT decodes the JSON first, because the key is inside it.)*
2. **Decode.** At most 16 KB (16,384 bytes), UTF-8, valid JSON, a JSON object. `NaN`, `Infinity` and
   `-Infinity` are rejected (Python's `json` module would accept them).
3. **Validate fields**, collecting every problem at once:
   - only `timestamp`, `readings`, `units` are allowed (typos such as `reading` are reported);
   - `timestamp` is optional; if present, an ISO 8601 string with a timezone, at most 5 minutes in
     the future;
   - `readings` is an object of 1 to 32 metrics; names match `^[A-Za-z0-9_.-]{1,64}$`; values are
     finite numbers, and booleans are rejected explicitly (`bool` is a subclass of `int`);
   - `units` is optional; each key must be a metric in `readings`, each value text of at most 32
     characters.
4. **Normalise.** Timestamps are converted to UTC; values to floats; a missing timestamp becomes the
   receive time.
5. **Store** in one transaction: the raw message, one reading per metric, and the device's
   `last_seen_at` and `last_protocol`.

### Database choice

- **PostgreSQL 18** in Docker: the web process and the MQTT listener write concurrently, which a
  client-server database handles well; `jsonb` stores the raw payloads; the composite index serves
  the time-series queries.
- **SQLite** when `POSTGRES_HOST` is not set: zero setup for local development and fast tests.
- All queries use the plain Django ORM and work on both (for example, "latest value per metric"
  uses a correlated subquery instead of PostgreSQL's `DISTINCT ON`). The test suite passes on both
  databases.
- A dedicated time-series database (TimescaleDB, InfluxDB) would only pay off at much larger
  volumes; a normal table with the right index is enough here.

### HTTP vs MQTT: when to use each

| | HTTP | MQTT |
|---|---|---|
| Model | Request/response, device to server | Publish/subscribe through a broker |
| Connection | A request per message (keep-alive optional) | One long-lived TCP connection |
| Overhead per message | Hundreds of bytes of headers | A few bytes of fixed header plus the topic |
| Feedback to the device | A status code per message (201, 400, 401…) | Only the broker's PUBACK; validation errors are logged on the platform, not returned |
| Delivery guarantees | The device must retry on failure | QoS 0/1/2; QoS 1 messages are queued while the subscriber is offline |
| Authentication here | `X-API-Key` header | Broker account plus `api_key` inside the payload |
| Network friendliness | Works through almost every firewall and proxy | Port 1883 may be blocked on some networks |
| Use it for | Occasional uploads, devices that sleep between readings, simple firmware, debugging with curl or Postman | Frequent small readings, unreliable or metered links, many devices, several consumers of the same data |

### Security design and known trade-offs

- **People** log in with a username and password (Django, PBKDF2-hashed). The browser uses session
  cookies with CSRF protection; logout is POST-only. The API accepts HTTP Basic (for Postman and
  scripts) and the session.
- **Devices never use their owner's password.** Each device has its own key: 32 random bytes from
  `secrets` (256 bits), base64url-encoded with a `dk_` prefix so a leaked key is recognisable.
  Only its SHA-256 hash and a 10-character display prefix are stored; comparison uses
  `hmac.compare_digest`. A fast hash is appropriate because the keys are long and random (unlike
  passwords, they cannot be guessed from a dictionary). The full key is shown once, at registration
  or rotation; rotation invalidates the old key immediately.
- **No probing of device IDs:** unknown device and wrong key give an identical 401. The
  "deactivated" 403 is only returned after the key has been verified.
- **Owner isolation:** every query is filtered by owner, so another user's device answers 404, the
  same as a device that does not exist.
- **Device-facing endpoint** uses no session authentication, so CSRF never applies and a logged-in
  browser cannot be tricked into posting telemetry.
- **Input handling:** size limit, strict JSON, allow-listed fields and metric names, finite numbers;
  the CSV export prefixes cells such as `=HYPERLINK(...)` so spreadsheets do not run them as formulas.
- **Broker:** anonymous access is off. Two accounts, from environment variables, loaded through the
  Mosquitto 2.1 password-file and acl-file plugins:
  - `platform` may read `iot/#` (plus `$SYS/broker/uptime` for the health check);
  - `device` may only publish to `iot/devices/+/telemetry` and can read nothing, so devices never
    see each other's messages or API keys. (The acl-file plugin accepts every SUBSCRIBE; what it
    enforces is that nothing is delivered without read permission.)
- **Trade-off: one shared broker account for all devices.** Anyone with the device broker password
  can publish to any device's topic. The platform still checks the API key in every message, so
  they cannot inject data without that device's key, but they can flood the broker. Per-device
  broker accounts (for example with Mosquitto's dynamic-security plugin) would close this; the
  shared account keeps setup to one password and keeps the broker independent of the database.
- **Trade-off: no TLS.** HTTP and MQTT run in plain text, so keys and passwords can be sniffed on the
  network. Acceptable for a local course setup; in production put HTTPS in front of gunicorn, use
  MQTT over TLS (port 8883), and set Django's secure-cookie and HSTS settings.
- **Trade-off: QoS 1 is at-least-once.** A message can be delivered twice after a crash; it is then
  stored twice (there is no de-duplication).
- **Secrets** come from environment variables (`.env`, not committed). docker-compose gives every
  container the same env file, which is simple but means each container sees all values.
- **Containers:** the app runs as an unprivileged user with `DEBUG` off; every image is pinned by
  digest and every Python package by hash (see below).

## 5. Tools and libraries

### Every tool used

| Tool | Version | Why |
|---|---|---|
| Python | 3.12.15 | Required language; slim official image |
| uv | 0.13.4 | Project and dependency manager: `pyproject.toml` + hash-locked `uv.lock` |
| Django | 5.2.18 (LTS) | Web framework: ORM, auth, admin, templates, migrations |
| Django REST framework | 3.18.3 | REST API views, serializers, Basic/session auth, pagination |
| psycopg (+ psycopg-binary) | 3.3.6 | PostgreSQL driver used by Django |
| gunicorn | 26.2.0 | Production WSGI server in Docker |
| WhiteNoise | 6.12.0 | Serves static files from gunicorn (compressed, content-hashed) |
| paho-mqtt | 2.1.0 | MQTT client for the listener and the simulator (callback API v2) |
| PostgreSQL | 18.6 | Database in Docker |
| SQLite | bundled with Python | Database for local development and tests |
| Eclipse Mosquitto | 2.1.2 | MQTT broker; also `mosquitto_pub`, `mosquitto_sub`, `mosquitto_passwd` |
| Chart.js | 4.5.1 | The device page chart (vendored, no CDN at runtime) |
| Archivo | variable font, google/fonts commit `95f4904` | UI typeface (self-hosted, OFL licence) |
| pytest / pytest-django | 9.1.1 / 4.14.0 | Automated tests |
| ruff | 0.17.2 | Linter and formatter |
| Docker Engine / Compose / Buildx | 29.9.2 / 5.6.1 / 0.38.1 | Containers, the stack, image digest checks |
| Postman | (user's own install) | Simulating devices over HTTP and MQTT, as the assignment asks |
| Playwright for Python + Chromium headless shell | 1.64.1 / 156 | Screenshots for this README (`uv run --with playwright`, not a project dependency) |
| curl, jq, OpenSSL | system | Verification commands below |
| Git / GitHub CLI | 2.53.0 / 2.102.1 | Version control; `gh attestation verify` for the uv image |

### Dependency verification

All numbers and hashes below were looked up on **2026-10-23**.

**uv.lock:** every SHA-256 hash in `uv.lock` (19 packages, 63 files, transitive packages included)
matched the digests PyPI publishes for that exact version. uv re-checks these hashes on every
install, including `uv sync --locked` in the Docker build.

**Direct Python dependencies.** The wheel hash is the file the Docker image installs. Pure-Python
packages have one wheel for every platform; `psycopg-binary` is platform-specific, so both Linux
wheels are listed (the image picks the one for the build machine). Dev dependencies are not in the
image; their Linux wheels are listed.

| Package | Version | Purpose | Downloads | Wheel SHA-256 | How confirmed |
|---|---|---|---|---|---|
| django | 5.2.18 | Web framework | not fetched ¹ | `92ed81d500be6408ecd704d7bd1366c534f30427bffcc63c5fefb129561aec7c` | uv.lock = PyPI JSON ²; github.com/django/django, releases since 2010 |
| djangorestframework | 3.18.3 | REST API | not fetched ¹ | `8544bb674846731b1e3c9b309236ee1dc412905a0aa725be2ec193ca950a7d12` | uv.lock = PyPI JSON ²; github.com/encode/django-rest-framework, since 2011 |
| psycopg | 3.3.6 | PostgreSQL driver | not fetched ¹ | `a1db9f7148b06a28606767efaca51fa6f9398c5c0a3810519be69d7000bdb631` | uv.lock = PyPI JSON ²; github.com/psycopg/psycopg, since 2021 |
| psycopg-binary (`[binary]` extra) | 3.3.6 | Compiled libpq for psycopg | not fetched ¹ | arm64: `37d40450659401600e6d043ff586c89a71a69f33cbb8bcdba6cdb2569beecdbe`<br>amd64: `1679a1cb93fbe5a6d1fd58d82cbddcc6fcb8c61446ba7cae6eb2a7b19bc585de` | uv.lock = PyPI JSON ²; same project as psycopg. The image built for this report installed the arm64 wheel |
| gunicorn | 26.2.0 | WSGI server | not fetched ¹ | `bd249d0b3f7972f7432f0a6b6ff3b3ee2d129f70cd1ff6c09a9dd9e29a2b88e3` | uv.lock = PyPI JSON ²; github.com/benoitc/gunicorn, since 2010 |
| whitenoise | 6.12.0 | Static files | not fetched ¹ | `fc5e8c572e33ebf24795b47b6a7da8da3c00cff2349f5b04c02f28d0cc5a3cc2` | uv.lock = PyPI JSON ²; github.com/evansd/whitenoise, since 2013 |
| paho-mqtt | 2.1.0 | MQTT client | not fetched ¹ | `6db9ba9b34ed5bc6b6e3812718c7e06e2fd7444540df2455d2c51bd58808feee` | uv.lock = PyPI JSON ²; eclipse.org/paho (Eclipse Foundation), since 2013 |
| pytest (dev) | 9.1.1 | Test runner | not fetched ¹ | `37a86b45efb9a47a61a36449063e8e18d0cab3161329fc099eb21783169c4f0c` | uv.lock = PyPI JSON ²; github.com/pytest-dev/pytest, since 2010 |
| pytest-django (dev) | 4.14.0 | Django test integration | not fetched ¹ | `c533b08d89cc675efcd5398eea270b34547e35f9a3608e2c9748dd88428ea187` | uv.lock = PyPI JSON ²; github.com/pytest-dev/pytest-django, since 2012 |
| ruff (dev) | 0.17.2 | Lint and format | not fetched ¹ | arm64: `b7d0906677d89bbf3cf73cde64b5bbe2ab35df3ae43e49ee2627301e91265bac`<br>amd64: `c60f93fec7142dba5b8f487f94bf2f6231dae24dc11e4c48648347c8b0720004` | uv.lock = PyPI JSON ²; github.com/astral-sh/ruff, since 2022 |

¹ **PyPI download counts were not collected.** pypistats.org was blocked by the build sandbox's
firewall, and the repository owner chose to skip this check. As a substitute signal against
typosquatting, each package's PyPI metadata was checked: it links to the project's official
repository and has years of release history (shown in the last column).
² Every SHA-256 in `uv.lock` matched `https://pypi.org/pypi/<name>/<version>/json` (`scripts/verify_lock.py`).

**Docker images and vendored files.** Images are pinned as `name:tag@sha256:<multi-platform index
digest>`, so the stack runs on amd64 and arm64.

| Name | Version / tag | Purpose | Downloads | Digest or checksum | How confirmed |
|---|---|---|---|---|---|
| `python` | `3.12.15-slim-trixie` (same digest as `3.12-slim`) | Base image | 9,456,192,605 pulls, all time, Docker Hub, 2026-10-23 | `sha256:a0f57064cbdcd6285fa45f51237ab0b35ea8ebaed06a1f5973e89e19dfb86704` | Registry (`docker buildx imagetools inspect`) = Docker Hub tag API |
| `ghcr.io/astral-sh/uv` | `0.13.4` | uv binary for the image | not published (GHCR) | `sha256:9f130421e930bfbdc563c00740466603f8723158e90297d07957c2294640262b` | Registry = `gh attestation verify`: SLSA v1 provenance signed by `astral-sh/uv/.github/workflows/publish-docker-image.yml` (commit `7456b60`) for this digest |
| `postgres` | `18.6-alpine` | Database | 12,004,314,320 pulls, all time, Docker Hub, 2026-10-23 | `sha256:898c60cb390d1085bc97bdd6a1ae968757421df394b071848b52b1c09c89d6a5` | Registry = Docker Hub tag API |
| `eclipse-mosquitto` | `2.1.2-alpine` | MQTT broker | 690,300,186 pulls, all time, Docker Hub, 2026-10-23 | `sha256:af2da74b42274e53e90f907800887ca9ac7930ad9979003d757ebd79af043ded` | Registry = Docker Hub tag API |
| Chart.js `static/vendor/chart.umd.min.js` | 4.5.1 | Chart library | not fetched ³ | SHA-256 `48444a82d4edcb5bec0f1965faacdde18d9c17db3063d042abada2f705c9f54a` | npm tarball matched `dist.integrity` (sha512) and `dist.shasum`; the committed file is byte-identical to `package/dist/chart.umd.min.js` in it. **The jsDelivr download could not be compared** ⁴ |
| Archivo `static/fonts/Archivo-Variable.ttf` | google/fonts `95f4904` | UI font | n/a | SHA-256 `0e094a7d3c7c4c25cf1310c4b30014f1dae9332220b1c2c88f4fa996f0b05053` | **Single source:** git blob SHA `cc64253d…` equals GitHub's for that commit. The upstream file (Omnibus-Type/Archivo) differs because Google Fonts post-processes fonts, so it is not a second confirmation |

³ api.npmjs.org was blocked by the sandbox firewall; the owner chose to skip download counts.
⁴ cdn.jsdelivr.net was blocked by the sandbox firewall during the build, so the file was taken
from the verified npm tarball. The jsDelivr comparison command is listed below; it is the one check
in this section that has not been run.

### Commands to repeat every check

```bash
# Python: every hash in uv.lock against PyPI (standard library only)
uv run python scripts/verify_lock.py

# Docker images: index digest from the registry, and from Docker Hub's tag API
docker buildx imagetools inspect python:3.12.15-slim-trixie
curl -s https://hub.docker.com/v2/repositories/library/python/tags/3.12.15-slim-trixie | jq -r .digest
# (same for postgres:18.6-alpine and eclipse-mosquitto:2.1.2-alpine)

# Docker Hub pull counts (all time)
curl -s https://hub.docker.com/v2/repositories/library/postgres/ | jq .pull_count

# uv image: registry digest, then the signed build provenance (needs gh auth login)
docker buildx imagetools inspect ghcr.io/astral-sh/uv:0.13.4
gh attestation verify oci://ghcr.io/astral-sh/uv:0.13.4 --repo astral-sh/uv

# Chart.js: npm tarball against the registry's integrity value, then the vendored file
# (on macOS use "shasum -a 256" instead of sha256sum)
TMP=$(mktemp -d)
curl -s -o $TMP/chart.tgz https://registry.npmjs.org/chart.js/-/chart.js-4.5.1.tgz
curl -s https://registry.npmjs.org/chart.js/4.5.1 | jq -r .dist.integrity
echo "sha512-$(openssl dgst -sha512 -binary $TMP/chart.tgz | openssl base64 -A)"   # must match
tar -xzf $TMP/chart.tgz -C $TMP package/dist/chart.umd.min.js
sha256sum $TMP/package/dist/chart.umd.min.js static/vendor/chart.umd.min.js        # must match
curl -s https://cdn.jsdelivr.net/npm/chart.js@4.5.1/dist/chart.umd.min.js | sha256sum   # not run, see note 4

# Download counts (not collected for this report, see notes 1 and 3)
curl -s https://pypistats.org/api/packages/django/recent
curl -s https://api.npmjs.org/downloads/point/last-month/chart.js

# Font: git blob SHA of the vendored file vs GitHub's
git hash-object static/fonts/Archivo-Variable.ttf
curl -s "https://api.github.com/repos/google/fonts/contents/ofl/archivo?ref=95f4904fc8bcf26d3420fe315560c96417c6dec7" | jq -r '.[] | select(.name == "Archivo[wdth,wght].ttf") | .sha'
```

## 6. API documentation

Base URL: `http://localhost:8000/api/v1`. All requests and responses are JSON (except the CSV
export). Times are ISO 8601 in UTC, written with `Z`.

### Authentication

| Who | How | Used by |
|---|---|---|
| **Users** | HTTP Basic (`-u username:password`) or the browser session | Every endpoint except the two below |
| **Devices** | `X-API-Key: dk_…` header, nothing else | `POST /devices/{id}/telemetry/` |
| **Anyone** | none | `POST /auth/register/` |

Missing or wrong user credentials return **401** with `WWW-Authenticate: Basic`. A device that
belongs to another user returns **404**, exactly like a device that does not exist.

### Error format

Every error, on every endpoint, has the same shape:

```json
{"error": {"code": "invalid_payload", "message": "The payload is invalid. See details for each field.",
           "details": {"readings.temperature": ["Must be a number (true, false, strings and null are not allowed)."]}}}
```

| Code | Status | Meaning |
|---|---|---|
| `validation_error` | 400 | A request field is invalid (`details` per field) |
| `invalid_payload` | 400 | Telemetry payload rejected (`details` per field) |
| `parse_error` | 400 | The request body is not valid JSON |
| `not_authenticated` / `authentication_failed` | 401 | No or wrong username/password |
| `invalid_credentials` | 401 | Telemetry: unknown device or wrong API key (deliberately the same) |
| `device_inactive` | 403 | Telemetry: the device is deactivated |
| `not_found` | 404 | No such device in your account, or no such endpoint |
| `method_not_allowed` | 405 | Wrong HTTP method |
| `payload_too_large` | 413 | Telemetry body over 16 KB |

### Endpoints

The curl examples use these shell variables (Bash/zsh syntax):

```bash
BASE=http://localhost:8000
USER=alice PASS=correct-horse-battery-staple
DEVICE_ID=7d14b100-2174-4e9a-a592-f634c83fe15f   # from "Register a device"
API_KEY=dk_8R0ii3jStnAMr8L5MDTvJNVCIKszuZ8dbq9HkpG_Wzw   # shown once at registration
```

| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/auth/register/` | none | Create a user |
| GET | `/auth/me/` | user | The current user |
| GET | `/devices/` | user | List your devices |
| POST | `/devices/` | user | Register a device (returns its API key once) |
| GET | `/devices/{id}/` | user | One device |
| PATCH | `/devices/{id}/` | user | Change name, description, location, is_active |
| DELETE | `/devices/{id}/` | user | Delete a device and its data |
| POST | `/devices/{id}/rotate-key/` | user | New API key; the old one stops working |
| POST | `/devices/{id}/telemetry/` | device key | Send readings |
| GET | `/devices/{id}/readings/` | user | Readings, newest first, paginated |
| GET | `/devices/{id}/readings/latest/` | user | Latest value of each metric |
| GET | `/devices/{id}/readings/stats/` | user | Count, min, max, avg, first/last timestamp |
| GET | `/devices/{id}/readings/export/` | user | Readings as CSV |
| GET | `/devices/{id}/messages/` | user | Raw message log with protocol |

#### POST /auth/register/

Request `{"username": "...", "password": "..."}`. Django's password rules apply (at least 8
characters, not too common, not all digits, not similar to the username).
**201** returns the user. **400** `validation_error` (username taken, weak password, missing field).

```bash
curl -s -X POST $BASE/api/v1/auth/register/ -H "Content-Type: application/json" \
  -d "{\"username\": \"$USER\", \"password\": \"$PASS\"}"
# {"id":4,"username":"alice","date_joined":"2026-10-23T10:00:20.730826Z","device_count":0}
```

#### GET /auth/me/

**200** the authenticated user (same fields as above). **401** without valid credentials.

```bash
curl -s -u "$USER:$PASS" $BASE/api/v1/auth/me/
```

#### POST /devices/ and GET /devices/

Request `{"name": "...", "description": "...", "location": "..."}` (only `name` is required).
**201** returns the device **plus `api_key`, the only time the full key is shown**, and a `Location`
header. `GET` returns a JSON array of your devices (never with `api_key`). Errors: **400**, **401**.

```bash
curl -s -u "$USER:$PASS" -X POST $BASE/api/v1/devices/ -H "Content-Type: application/json" \
  -d '{"name": "Greenhouse sensor", "location": "Greenhouse 2"}'
# {"id":"7d14b100-2174-4e9a-a592-f634c83fe15f","name":"Greenhouse sensor","description":"",
#  "location":"Greenhouse 2","is_active":true,"status":"never_seen","api_key_prefix":"dk_8R0ii3j",
#  "created_at":"2026-10-23T10:00:21.011401Z","last_seen_at":null,"last_protocol":"",
#  "api_key":"dk_8R0ii3jStnAMr8L5MDTvJNVCIKszuZ8dbq9HkpG_Wzw"}

curl -s -u "$USER:$PASS" $BASE/api/v1/devices/
```

`status` is `online`, `offline` or `never_seen`.

#### GET, PATCH, DELETE /devices/{id}/

`PATCH` accepts any of `name`, `description`, `location`, `is_active`; read-only fields are
ignored. **200** returns the device; `DELETE` returns **204**. Errors: **400**, **401**, **404**,
**405** (`PUT` is not supported).

```bash
curl -s -u "$USER:$PASS" -X PATCH $BASE/api/v1/devices/$DEVICE_ID/ \
  -H "Content-Type: application/json" -d '{"description": "ESP32 + SHT31"}'
curl -s -u "$USER:$PASS" -X DELETE $BASE/api/v1/devices/$DEVICE_ID/
```

#### POST /devices/{id}/rotate-key/

**200** `{"id": "...", "api_key": "dk_...", "api_key_prefix": "dk_..."}`. The old key is rejected from
that moment. Errors: **401**, **404**.

```bash
curl -s -u "$USER:$PASS" -X POST $BASE/api/v1/devices/$DEVICE_ID/rotate-key/
```

#### POST /devices/{id}/telemetry/ (device-facing)

Header `X-API-Key: <device key>`. No user login, no CSRF. The trailing slash is optional.
Body (the same JSON as over MQTT, without `api_key`):

```json
{"timestamp": "2026-10-23T14:05:00Z",
 "readings": {"temperature": 22.4, "humidity": 41},
 "units": {"temperature": "°C", "humidity": "%"}}
```

| Field | Rules |
|---|---|
| `timestamp` | Optional. ISO 8601 with a timezone (`Z` or `+02:00`); at most 5 minutes in the future. Defaults to the receive time. |
| `readings` | Required. 1 to 32 entries. Names: `^[A-Za-z0-9_.-]{1,64}$`. Values: finite numbers (no booleans, strings, null, NaN, Infinity). |
| `units` | Optional. Keys must appear in `readings`; values are text up to 32 characters. |
| whole body | At most 16 KB; a JSON object; no other top-level fields. |

**201** `{"message_id": 577, "readings_stored": 2, "received_at": "2026-10-23T10:00:21.204037Z"}`.
Errors: **400** `invalid_payload` with details, **401** `invalid_credentials` (unknown device and
wrong key look identical), **403** `device_inactive`, **413** `payload_too_large`.

```bash
curl -s -X POST $BASE/api/v1/devices/$DEVICE_ID/telemetry/ \
  -H "Content-Type: application/json" -H "X-API-Key: $API_KEY" \
  -d '{"readings": {"temperature": 22.4, "humidity": 41}, "units": {"temperature": "°C", "humidity": "%"}}'

curl -s -X POST $BASE/api/v1/devices/$DEVICE_ID/telemetry/ \
  -H "Content-Type: application/json" -H "X-API-Key: $API_KEY" \
  -d '{"readings": {"temperature": true, "bad name": 1}}'
# {"error":{"code":"invalid_payload","message":"The payload is invalid. See details for each field.",
#  "details":{"readings.temperature":["Must be a number (true, false, strings and null are not allowed)."],
#             "readings.bad name":["Invalid metric name: use 1 to 64 letters, digits, '_', '.' or '-'."]}}}
```

#### GET /devices/{id}/readings/

Query parameters, all optional: `metric`, `from` (inclusive), `to` (exclusive), `limit` (default
100, at most 1000), `offset`. `from`/`to` are ISO 8601; without a timezone UTC is assumed; write `+`
as `%2B` in URLs. **200** paginated, newest first. Errors: **400** (bad date, `from` not before
`to`), **401**, **404**.

```bash
curl -s -u "$USER:$PASS" "$BASE/api/v1/devices/$DEVICE_ID/readings/?metric=temperature&limit=2"
# {"count":2,"next":null,"previous":null,"results":[
#   {"id":1451,"metric":"temperature","value":22.9,"unit":"°C","timestamp":"2026-10-23T10:00:21.254740Z","message_id":578},
#   {"id":1449,"metric":"temperature","value":22.4,"unit":"°C","timestamp":"2026-10-23T10:00:21Z","message_id":577}]}
```

#### GET /devices/{id}/readings/latest/

**200** the newest reading of every metric, plus the device status (the dashboard polls this every
5 seconds). Errors: **401**, **404**.

```bash
curl -s -u "$USER:$PASS" $BASE/api/v1/devices/$DEVICE_ID/readings/latest/
# {"device_id":"7d14…","status":"online","last_seen_at":"2026-10-23T10:00:21.254740Z","last_protocol":"mqtt",
#  "readings":[{"id":1452,"metric":"humidity","value":40.0,"unit":"%","timestamp":"…","message_id":578},
#              {"id":1451,"metric":"temperature","value":22.9,"unit":"°C","timestamp":"…","message_id":578}]}
```

#### GET /devices/{id}/readings/stats/

Same `metric`, `from`, `to` filters. **200** one entry per metric. Errors: **400**, **401**, **404**.

```bash
curl -s -u "$USER:$PASS" "$BASE/api/v1/devices/$DEVICE_ID/readings/stats/?metric=temperature"
# {"device_id":"7d14…","from":null,"to":null,"metrics":[{"metric":"temperature","count":2,"min":22.4,
#  "max":22.9,"avg":22.65,"first_timestamp":"2026-10-23T10:00:21Z","last_timestamp":"2026-10-23T10:00:21.254740Z"}]}
```

#### GET /devices/{id}/readings/export/

Same filters; **200** `text/csv` download, oldest first, columns
`timestamp,metric,value,unit,protocol,message_id`. Errors: **400**, **401**, **404**.

```bash
curl -s -u "$USER:$PASS" "$BASE/api/v1/devices/$DEVICE_ID/readings/export/?metric=temperature"
# timestamp,metric,value,unit,protocol,message_id
# 2026-10-23T10:00:21Z,temperature,22.4,°C,http,577
# 2026-10-23T10:00:21.254740Z,temperature,22.9,°C,mqtt,578
```

#### GET /devices/{id}/messages/

`limit`/`offset` pagination, newest first. Each message has `protocol` (`http` or `mqtt`),
`received_at`, `device_timestamp`, `payload` (without any API key) and `readings_count`.
Errors: **401**, **404**.

```bash
curl -s -u "$USER:$PASS" "$BASE/api/v1/devices/$DEVICE_ID/messages/?limit=1"
```

### MQTT interface

| | |
|---|---|
| Broker | `mqtt://localhost:1883` (MQTT 3.1.1; 5.0 clients also work) |
| Broker login | username `device`, password `MQTT_DEVICE_PASSWORD` from `.env` (default in `.env.example`: `change-me-device-password`) |
| Topic | `iot/devices/{device_id}/telemetry` |
| QoS | Publish with **QoS 1**: the broker then queues the message if the listener is restarting. QoS 0 works but can be lost. |
| Payload | The telemetry JSON above **plus `"api_key"`** (MQTT 3.1.1 has no headers). The key is removed before the payload is stored. |
| Result | The broker only confirms receipt (PUBACK). Accepted and rejected messages, with the reason, appear in `docker compose logs mqtt-listener`; the data shows up in the API and dashboard. |

```json
{"api_key": "dk_8R0ii3jStnAMr8L5MDTvJNVCIKszuZ8dbq9HkpG_Wzw",
 "timestamp": "2026-10-23T14:05:00Z",
 "readings": {"temperature": 22.9, "humidity": 40},
 "units": {"temperature": "°C", "humidity": "%"}}
```

**mosquitto_pub** (installed locally, or use the copy in the broker container):

```bash
docker compose exec mosquitto mosquitto_pub -h localhost -q 1 \
  -u device -P change-me-device-password \
  -t "iot/devices/$DEVICE_ID/telemetry" \
  -m '{"api_key": "'"$API_KEY"'", "readings": {"temperature": 22.9, "humidity": 40}, "units": {"temperature": "°C", "humidity": "%"}}'
```

**Postman (MQTT request):**

1. In Postman select **New → MQTT**.
2. Server URL: `mqtt://localhost:1883`.
3. Under authentication, enter username `device` and password `change-me-device-password` (or
   your `MQTT_DEVICE_PASSWORD`). Leave the client ID as generated.
4. Select **Connect**.
5. In the message area, set topic `iot/devices/<device id>/telemetry`, QoS **1**, and paste the JSON
   payload above with your device's `api_key`.
6. Select **Send**, then check the device page or `GET .../readings/latest/`.

These steps follow Postman's MQTT client; the values themselves (broker, login, topic, payload) were
verified with `mosquitto_pub`, the simulator and the smoke test, but not inside Postman.

## 7. Setup

### With Docker (recommended)

Requirements: Docker with Compose.

```bash
git clone https://github.com/D0rs4n/iot.git
cd iot
docker compose up --build            # add -d to run in the background
```

Then, in a second terminal:

```bash
docker compose exec web python manage.py seed_demo         # demo user, 2 devices, 24 h of data
docker compose exec web python manage.py createsuperuser   # optional, for /admin/
```

- Dashboard: <http://localhost:8000> (demo login: `demo` / `iot-demo-2026`)
- REST API: <http://localhost:8000/api/v1/>
- MQTT broker: `mqtt://localhost:1883`
- Admin: <http://localhost:8000/admin/>

The stack is `db` (PostgreSQL), `mosquitto`, `web` (applies migrations, then runs gunicorn with
`DEBUG` off) and `mqtt-listener` (the same image), each with a health check. It works from a fresh
clone because Compose reads `.env.example`. **To use your own secrets**, copy it to `.env` and change
the values; `.env` overrides `.env.example` and is never committed:

```bash
cp .env.example .env
docker compose up --build -d
```

Useful commands: `docker compose ps`, `docker compose logs -f mqtt-listener`, `docker compose down`
(add `-v` to delete the database and broker volumes).

### Local development (without Docker for the app)

Requirements: [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 if needed) and a broker:
the project's Mosquitto container or a local Mosquitto.

```bash
uv sync                                    # creates .venv from uv.lock
cp .env.example .env                       # DJANGO_DEBUG=1, SQLite (POSTGRES_HOST is not set)
uv run --env-file .env python manage.py migrate
uv run --env-file .env python manage.py seed_demo
uv run --env-file .env python manage.py runserver
```

In a second terminal, start the broker and the listener:

```bash
docker compose up -d mosquitto
uv run --env-file .env python manage.py run_mqtt_listener
```

Tip: `export UV_ENV_FILE=.env` once per shell lets you drop `--env-file .env`. Do not run a local
listener and the Docker `mqtt-listener` against the same broker at the same time: they share a
client ID and would keep disconnecting each other.

**Settings** are environment variables, all documented in [`.env.example`](../.env.example):
`DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`,
`DJANGO_LOG_LEVEL`, `POSTGRES_DB/USER/PASSWORD` (`POSTGRES_HOST` only in `docker-compose.yml`),
`MQTT_HOST/PORT`, `MQTT_PLATFORM_USERNAME/PASSWORD`, `MQTT_DEVICE_USERNAME/PASSWORD`,
`MQTT_CLIENT_ID`, `MQTT_PUBLIC_HOST/PORT`, `DEVICE_ONLINE_WINDOW_SECONDS`.

**Maintenance:** `python manage.py purge_readings --older-than-days 30 [--dry-run]` deletes readings
measured, and raw messages received, before the cut-off.

## 8. Testing

### Automated tests

```bash
uv run pytest                 # 193 tests, about a second, on SQLite
uv run ruff check .           # lint
uv run ruff format --check .  # formatting
```

| File | Tests | Covers |
|---|---|---|
| `tests/test_ingestion.py` | 58 | The shared service: valid payloads, every rejection rule (timestamp, readings, names, booleans, NaN/Infinity, 1e999, units, unknown fields, size, encoding), wrong/missing/rotated keys, unknown and malformed IDs, inactive devices |
| `tests/test_api.py` | 59 | Every HTTP endpoint and status code, the error format, CSV export, and owner isolation (another user's device is 404 on every endpoint) |
| `tests/test_mqtt.py` | 24 | `handle_message()` without a broker: valid message stored (API key not kept), bad topic, bad JSON, wrong/missing key, inactive device, oversized payload, log escaping; listener callbacks (QoS 1 subscribe on every connect, health file, survives errors) |
| `tests/test_web.py` | 32 | Pages and actions, the one-time key page, rotate/deactivate/delete, owner isolation in the UI, chart data |
| `tests/test_accounts.py`, `test_devices.py`, `test_commands.py` | 20 | Login, sign-up, POST-only logout, key hashing, status, admin, `seed_demo`, `purge_readings` |

The same suite also passes on PostgreSQL (start a throwaway database, then point the tests at it):

```bash
docker run -d --name iot-test-db -e POSTGRES_PASSWORD=test -p 127.0.0.1:5433:5432 \
  postgres:18.6-alpine@sha256:898c60cb390d1085bc97bdd6a1ae968757421df394b071848b52b1c09c89d6a5
POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=5433 POSTGRES_USER=postgres POSTGRES_PASSWORD=test \
  POSTGRES_DB=postgres uv run pytest
docker rm -f iot-test-db
```

### End-to-end smoke test

With the Docker stack running, this registers a user and a device, sends one message over HTTP and
one over MQTT, then reads everything back through the API:

```bash
uv run --env-file .env.example python scripts/smoke_test.py
```

```text
PASS  platform is up (GET /healthz/)  (HTTP 200)
PASS  register user (POST /auth/register/)  (HTTP 201)
PASS  register device (POST /devices/)
PASS  send telemetry over HTTP  (HTTP 201: {'message_id': 1, 'readings_stored': 3, ...})
PASS  send telemetry over MQTT (QoS 1 acknowledged by the broker)
PASS  wrong API key is rejected with 401  (HTTP 401)
PASS  both messages stored, one per protocol (GET /messages/)  (protocols seen: ['http', 'mqtt'])
PASS  readings stored (GET /readings/)  (6 readings)
PASS  latest value per metric (GET /readings/latest/)  (status online, last protocol mqtt)
PASS  statistics (GET /readings/stats/)  (temperature count=2 min=20.65 max=20.83)
PASS  clean up: delete the test device  (HTTP 204)

All checks passed.
```

### Device simulator

`scripts/simulate_device.py` sends random-walk temperature, humidity and pressure readings, using
only paho-mqtt and the standard library:

```bash
uv run python scripts/simulate_device.py --protocol http --device-id $DEVICE_ID --api-key $API_KEY
uv run --env-file .env python scripts/simulate_device.py --protocol mqtt \
  --device-id $DEVICE_ID --api-key $API_KEY --interval 2 --count 10
```

Options: `--interval` (seconds, default 5), `--count` (default 0 = until Ctrl+C), `--base-url`,
`--mqtt-host`, `--mqtt-port`, `--mqtt-username`, `--mqtt-password` (defaults from
`MQTT_DEVICE_USERNAME` / `MQTT_DEVICE_PASSWORD`). Open the device page while it runs to watch the
chart move.

## 9. Project structure

```text
iotplatform/            Django project: settings, URLs, error format, static storage, health check
  settings.py           every setting from os.environ (SQLite or PostgreSQL)
  test_settings.py      the same plus test-only tweaks (used by pytest)
  errors.py             {"error": {...}} for the API, JSON 404/500 under /api/
accounts/               custom User model, sign-up form and page, register/me API
devices/                Device model (API key hashing, status), register/rotate services, API
telemetry/
  services.py           ingest(): authentication, validation, normalisation, storage
  mqtt.py               handle_message(topic, payload) for MQTT messages
  api.py                telemetry endpoint and reading/message/CSV endpoints
  queries.py            portable read queries (latest per metric, stats, chart series)
  management/commands/  run_mqtt_listener, seed_demo, purge_readings
dashboard/              server-rendered pages, device actions, chart data, template filters
templates/              Django templates (base, auth pages, dashboard)
static/                 app.css (design tokens), app.js, device.js, vendored Chart.js, Archivo font
mosquitto/              mosquitto.conf and the entrypoint that writes password and ACL files
scripts/                simulate_device.py, smoke_test.py, verify_lock.py, take_screenshots.py
tests/                  pytest suite
docs/                   DESIGN.md (visual design) and screenshots
Dockerfile, docker-compose.yml, pyproject.toml, uv.lock, .env.example
```

## 10. Limitations and future work

- **TLS:** HTTP and MQTT are unencrypted. Add HTTPS (a reverse proxy in front of gunicorn) and MQTT
  over TLS on port 8883, and turn on secure cookies and HSTS.
- **Per-device broker credentials:** replace the shared `device` account with one broker account
  (or client certificate) per device, for example via Mosquitto's dynamic-security plugin, created
  when a device is registered.
- **CoAP:** a third protocol for very constrained devices (UDP, small binary headers); it would be
  one more entry point calling the same `ingest()`.
- **Downlink commands:** send commands or configuration to devices (for example on
  `iot/devices/{id}/commands`), with acknowledgements.
- **Rate limiting and quotas** per device and per user, to stop floods.
- **De-duplication:** a message ID in the payload would make QoS 1 redeliveries idempotent.
- **Scale:** the latest-per-metric query and chart downsampling scan a device's readings; at large
  volumes use a time-series database or pre-aggregated tables.

## 11. Screenshots and source code

Screenshots were taken with `scripts/take_screenshots.py` (Playwright) from the Docker stack loaded
with `seed_demo`.

**Dashboard:** devices as equipment asset tags, with LED status, wire-coloured protocol badges and
latest values.

![Dashboard](screenshots/dashboard.png)

**Device page:** latest readings, the live strip-chart recorder, the message log with HTTP/MQTT
badges, and device details.

![Device page](screenshots/device.png)

**API key, shown once,** with ready-to-run curl, mosquitto_pub and Postman examples for that device.

![API key page](screenshots/api-key.png)

**Empty states are instructions:** a device without data shows how to send its first reading.

![Device without data](screenshots/device-empty.png)

| Log in | Phone width (360 px) |
|---|---|
| ![Login](screenshots/login.png) | ![Dashboard on a phone](screenshots/dashboard-mobile.png) |

The visual design (neo-brutalist, grounded in electronics hardware) is documented in
[docs/DESIGN.md](DESIGN.md).

**Source code:** <https://github.com/D0rs4n/iot>
