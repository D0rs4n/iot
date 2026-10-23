"""manage.py seed_demo: a demo user, two devices and a day of readings.

Every historical message goes through the normal ingestion service (with its
receive time set in the past), so demo data is validated and stored exactly
like real HTTP and MQTT traffic. Running the command again resets the demo
user's devices and prints fresh API keys.
"""

import math
import random
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from devices.models import Protocol
from devices.services import register_device
from telemetry.services import ingest

INTERVAL = timedelta(minutes=5)
HISTORY = timedelta(hours=24)


def daily_wave(moment, peak_hour):
    """-1..1, highest at peak_hour (UTC): a simple day/night cycle."""
    hours = moment.hour + moment.minute / 60
    return math.cos((hours - peak_hour) / 24 * 2 * math.pi)


class RandomWalk:
    """A value that drifts randomly but is pulled back towards a target."""

    def __init__(self, rng, start, step):
        self.rng, self.value, self.step = rng, start, step

    def next(self, target):
        self.value += self.rng.uniform(-self.step, self.step) + (target - self.value) * 0.2
        return round(self.value, 2)


class Command(BaseCommand):
    help = "Create a demo user with two devices and 24 hours of historical readings."

    def add_arguments(self, parser):
        parser.add_argument("--username", default="demo")
        parser.add_argument("--password", default="iot-demo-2026")

    @transaction.atomic
    def handle(self, *args, **options):
        rng = random.Random(2026)  # same shape of data on every run
        now = timezone.now().replace(second=0, microsecond=0)

        user, created = User.objects.get_or_create(username=options["username"])
        user.set_password(options["password"])
        user.save()
        user.devices.all().delete()  # start from a clean slate on re-runs

        greenhouse, greenhouse_key = register_device(
            user,
            "Greenhouse sensor",
            location="Greenhouse 2, north bench",
            description="ESP32 with an SHT31 (temperature, humidity) and a BH1750 light sensor.",
        )
        boiler, boiler_key = register_device(
            user,
            "Boiler room monitor",
            location="Basement",
            description="Raspberry Pi Pico W reading water temperature and pressure.",
        )

        temperature = RandomWalk(rng, 21.0, 0.3)
        humidity = RandomWalk(rng, 60.0, 1.0)
        water = RandomWalk(rng, 62.0, 0.6)
        pressure = RandomWalk(rng, 1.5, 0.02)

        steps = int(HISTORY / INTERVAL)
        count = 0
        for i in range(steps + 1):
            moment = now - HISTORY + i * INTERVAL
            sun = daily_wave(moment, peak_hour=13)

            # The greenhouse reports over MQTT, with every third message over HTTP.
            readings = {
                "temperature": temperature.next(22 + 5 * sun),
                "humidity": humidity.next(58 - 12 * sun),
                "light": round(max(0.0, 900 * sun + rng.uniform(-40, 40)), 1),
            }
            payload = {
                "timestamp": moment.isoformat(),
                "readings": readings,
                "units": {"temperature": "°C", "humidity": "%", "light": "lx"},
            }
            protocol = Protocol.HTTP if i % 3 == 1 else Protocol.MQTT
            ingest(greenhouse.pk, greenhouse_key, payload, protocol, received_at=moment)
            count += 1

            # The boiler room monitor stopped reporting an hour ago (shows "offline").
            if moment <= now - timedelta(hours=1):
                payload = {
                    "timestamp": moment.isoformat(),
                    "readings": {
                        "water_temperature": water.next(62 + 4 * daily_wave(moment, 7)),
                        "pressure": pressure.next(1.5),
                    },
                    "units": {"water_temperature": "°C", "pressure": "bar"},
                }
                ingest(boiler.pk, boiler_key, payload, Protocol.HTTP, received_at=moment)
                count += 1

        # The devices were "registered" just before their history starts.
        user.devices.update(created_at=now - HISTORY - timedelta(minutes=10))

        self.stdout.write(self.style.SUCCESS(f"Demo data created: {count} messages."))
        self.stdout.write(
            f"\nLog in at http://localhost:8000/accounts/login/\n"
            f"  username: {user.username}\n"
            f"  password: {options['password']}\n"
        )
        for device, key in ((greenhouse, greenhouse_key), (boiler, boiler_key)):
            self.stdout.write(f"{device.name}\n  device ID: {device.pk}\n  API key:   {key}\n")
        self.stdout.write("The API keys are shown only now. Run seed_demo again to get new ones.")
