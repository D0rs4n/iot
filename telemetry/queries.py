"""Read-side queries for stored readings, shared by the REST API, the device
page (chart data) and the CSV export.

Everything here uses the plain Django ORM and works the same on SQLite and
PostgreSQL (no DISTINCT ON or other database-specific SQL).
"""

from datetime import UTC, datetime

from django.db.models import Avg, Count, Max, Min, OuterRef, Subquery

from .models import Reading


def parse_time(value):
    """Parse an ISO 8601 query parameter. A value without a timezone is UTC.

    Returns an aware datetime, or raises ValueError.
    """
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def readings_for(device, metric=None, start=None, end=None):
    """The device's readings, newest first, optionally filtered by metric and
    by a time range (start inclusive, end exclusive)."""
    readings = Reading.objects.filter(device=device)
    if metric:
        readings = readings.filter(metric=metric)
    if start:
        readings = readings.filter(timestamp__gte=start)
    if end:
        readings = readings.filter(timestamp__lt=end)
    return readings.order_by("-timestamp", "-id")


def latest_readings(device):
    """The newest reading of each metric the device has sent, sorted by metric.

    For every reading row, the subquery finds the id of the newest reading with
    the same metric; only rows that are that newest one are kept. This is one
    query and portable, unlike PostgreSQL's DISTINCT ON.
    """
    newest_of_metric = (
        Reading.objects.filter(device=device, metric=OuterRef("metric"))
        .order_by("-timestamp", "-id")
        .values("id")[:1]
    )
    return Reading.objects.filter(device=device, id=Subquery(newest_of_metric)).order_by("metric")


def reading_stats(readings):
    """Count, min, max, average and first/last timestamp per metric."""
    return (
        readings.order_by()  # drop the default ordering so GROUP BY is only "metric"
        .values("metric")
        .annotate(
            count=Count("id"),
            min=Min("value"),
            max=Max("value"),
            avg=Avg("value"),
            first_timestamp=Min("timestamp"),
            last_timestamp=Max("timestamp"),
        )
        .order_by("metric")
    )


def chart_series(device, metric, start, end, max_points=500):
    """Points for the device page chart: [[epoch_ms, value], ...], oldest first.

    Long ranges can hold far more readings than a chart can show, so the range
    is cut into at most max_points equal time buckets and each bucket becomes
    the average of its readings. Bucketing is done in Python so it works the
    same on every database.
    """
    rows = (
        readings_for(device, metric=metric, start=start, end=end)
        .order_by("timestamp", "id")
        .values_list("timestamp", "value")
    )
    start_ms = start.timestamp() * 1000
    bucket_ms = (end.timestamp() * 1000 - start_ms) / max_points

    buckets = {}  # bucket number -> [sum of timestamps, sum of values, count]
    for timestamp, value in rows:
        ms = timestamp.timestamp() * 1000
        bucket = buckets.setdefault(int((ms - start_ms) // bucket_ms), [0.0, 0.0, 0])
        bucket[0] += ms
        bucket[1] += value
        bucket[2] += 1

    return [
        [round(ms_sum / count), round(value_sum / count, 4)]
        for ms_sum, value_sum, count in (buckets[key] for key in sorted(buckets))
    ]
