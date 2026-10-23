from django import template
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from django.utils.timesince import timesince

register = template.Library()


@register.filter
def reading(value):
    """Format a sensor value: up to 3 decimals, no trailing zeros (22.4, 41, 0.125)."""
    if value is None:
        return ""
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


@register.filter
def ago(moment):
    """ "just now" for the last minute, otherwise "5 minutes ago", "1 hour ago"."""
    if (timezone.now() - moment).total_seconds() < 60:
        return "just now"
    return f"{timesince(moment, depth=1)} ago"


@register.simple_tag
def barcode(device_id, height=28):
    """A decorative barcode drawn from the device's UUID, for the asset tag look.

    Each hex digit of the ID becomes one black bar (1-4 units wide) followed
    by a gap (1-2 units). It is not a scannable code; the ID is printed in
    text next to it.
    """
    x = 0
    bars = []
    for digit in device_id.hex:
        value = int(digit, 16)
        width = value % 4 + 1
        bars.append((x, width))
        x += width + value // 8 + 1
    rects = format_html_join(
        "", '<rect x="{}" y="0" width="{}" height="{}"/>', ((bx, bw, height) for bx, bw in bars)
    )
    return format_html(
        '<svg class="barcode" viewBox="0 0 {} {}" preserveAspectRatio="none" '
        'aria-hidden="true" focusable="false">{}</svg>',
        x,
        height,
        rects,
    )
