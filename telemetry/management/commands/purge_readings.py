"""manage.py purge_readings --older-than-days N: delete old telemetry.

Deletes readings measured more than N days ago, and raw messages received more
than N days ago (their remaining readings go with them). Use --dry-run to see
the counts without deleting anything.
"""

from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from telemetry.models import Reading, TelemetryMessage


class Command(BaseCommand):
    help = "Delete readings and raw messages older than N days."

    def add_arguments(self, parser):
        parser.add_argument("--older-than-days", type=int, required=True, metavar="N")
        parser.add_argument("--dry-run", action="store_true", help="only report what would go")

    def handle(self, *args, **options):
        days = options["older_than_days"]
        if days < 1:
            raise CommandError("--older-than-days must be 1 or more.")
        cutoff = timezone.now() - timedelta(days=days)

        old_readings = Reading.objects.filter(timestamp__lt=cutoff)
        old_messages = TelemetryMessage.objects.filter(received_at__lt=cutoff)
        if options["dry_run"]:
            self.stdout.write(
                f"Dry run: would delete {old_readings.count()} readings measured and "
                f"{old_messages.count()} messages received before {cutoff:%Y-%m-%d %H:%M} UTC."
            )
            return

        with transaction.atomic():
            readings_deleted, _ = old_readings.delete()
            # Deleting a message also deletes its readings (on_delete=CASCADE).
            _, per_model = old_messages.delete()
        messages_deleted = per_model.get("telemetry.TelemetryMessage", 0)
        readings_deleted += per_model.get("telemetry.Reading", 0)
        self.stdout.write(
            self.style.SUCCESS(
                f"Deleted {readings_deleted} readings and {messages_deleted} messages "
                f"older than {days} day(s) (before {cutoff:%Y-%m-%d %H:%M} UTC)."
            )
        )
