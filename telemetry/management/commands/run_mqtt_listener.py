"""manage.py run_mqtt_listener: the MQTT subscriber process.

It runs separately from the web server (never inside Django's web process),
subscribes to iot/devices/+/telemetry and hands every message to
telemetry.mqtt.handle_message(), which uses the same ingestion service as the
HTTP API.

Reliability choices:
- Fixed client ID + clean_session=False: the broker keeps this listener's
  session, so QoS 1 messages published while it restarts are delivered when
  it reconnects (Mosquitto persists sessions to its data volume).
- Subscribing in on_connect: every reconnect re-subscribes.
- paho's network thread reconnects automatically with exponential backoff
  (1 s doubling up to 60 s).
- SIGINT/SIGTERM: disconnect cleanly and let the current message finish.
"""

import logging
import signal
import threading
from pathlib import Path

import paho.mqtt.client as mqtt
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections

from telemetry.mqtt import TOPIC_FILTER, handle_message

logger = logging.getLogger("telemetry.mqtt")

QOS = 1  # at least once


class Command(BaseCommand):
    help = "Subscribe to device telemetry on the MQTT broker and store it (runs until stopped)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--health-file",
            type=Path,
            help="Create this file while connected to the broker (used by the Docker healthcheck).",
        )

    def handle(self, *args, **options):
        self.health_file = options["health_file"]

        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=settings.MQTT_CLIENT_ID,
            clean_session=False,
            protocol=mqtt.MQTTv311,
        )
        client.username_pw_set(settings.MQTT_PLATFORM_USERNAME, settings.MQTT_PLATFORM_PASSWORD)
        client.reconnect_delay_set(min_delay=1, max_delay=60)
        client.on_connect = self.on_connect
        client.on_subscribe = self.on_subscribe
        client.on_message = self.on_message
        client.on_disconnect = self.on_disconnect

        # Signal handlers only set an event; the main thread then disconnects.
        # (Calling paho from inside a signal handler could deadlock on its locks.)
        stop = threading.Event()
        signal.signal(signal.SIGINT, lambda signum, frame: stop.set())
        signal.signal(signal.SIGTERM, lambda signum, frame: stop.set())

        logger.info(
            "Connecting to mqtt://%s:%s as %r (client ID %r)",
            settings.MQTT_HOST,
            settings.MQTT_PORT,
            settings.MQTT_PLATFORM_USERNAME,
            settings.MQTT_CLIENT_ID,
        )
        client.connect_async(settings.MQTT_HOST, settings.MQTT_PORT, keepalive=60)
        client.loop_start()  # network thread: connects, retries and reconnects

        # Python runs signal handlers only in the main thread, and the OS may
        # deliver the signal to paho's thread instead. Waking up every second
        # lets the main thread notice it; a wait without timeout could hang.
        while not stop.wait(timeout=1):
            pass
        logger.info("Stopping: disconnecting from the broker")
        client.disconnect()
        client.loop_stop()  # waits for the message being handled, if any
        self.set_healthy(False)
        logger.info("MQTT listener stopped")

    # --- paho callbacks (VERSION2 signatures), run in paho's network thread --

    def on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            # Wrong credentials or broker refusing: paho retries with backoff.
            logger.error("Broker refused the connection: %s", reason_code)
            return
        logger.info(
            "Connected (session present: %s); subscribing to %s with QoS %s",
            flags.session_present,
            TOPIC_FILTER,
            QOS,
        )
        client.subscribe(TOPIC_FILTER, qos=QOS)

    def on_subscribe(self, client, userdata, mid, reason_code_list, properties):
        for reason_code in reason_code_list:
            if reason_code.is_failure:
                logger.error("Subscription to %s refused: %s", TOPIC_FILTER, reason_code)
            else:
                logger.info("Subscribed to %s (granted %s)", TOPIC_FILTER, reason_code)
                self.set_healthy(True)

    def on_message(self, client, userdata, message):
        # A long-running process must drop database connections that timed
        # out or broke, before and after each unit of work (as Django does
        # around every HTTP request).
        close_old_connections()
        try:
            handle_message(message.topic, message.payload)
        except Exception:
            # handle_message() already rejects bad input without raising; this
            # catches unexpected failures (e.g. the database is down) so one
            # message cannot stop the listener.
            logger.exception("Unexpected error while handling a message on %r", message.topic)
        finally:
            close_old_connections()

    def on_disconnect(self, client, userdata, flags, reason_code, properties):
        self.set_healthy(False)
        if reason_code.is_failure:
            logger.warning("Disconnected from the broker (%s); reconnecting", reason_code)
        else:
            logger.info("Disconnected from the broker")

    def set_healthy(self, healthy):
        if self.health_file is None:
            return
        if healthy:
            self.health_file.touch()
        else:
            self.health_file.unlink(missing_ok=True)
