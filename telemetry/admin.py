from django.contrib import admin

from .models import Reading, TelemetryMessage


class ReadingInline(admin.TabularInline):
    model = Reading
    extra = 0
    readonly_fields = ["metric", "value", "unit", "timestamp"]
    exclude = ["device"]
    can_delete = False


@admin.register(TelemetryMessage)
class TelemetryMessageAdmin(admin.ModelAdmin):
    list_display = ["id", "device", "protocol", "received_at", "device_timestamp"]
    list_filter = ["protocol"]
    search_fields = ["device__name", "device__id"]
    date_hierarchy = "received_at"
    list_select_related = ["device"]
    inlines = [ReadingInline]


@admin.register(Reading)
class ReadingAdmin(admin.ModelAdmin):
    list_display = ["device", "metric", "value", "unit", "timestamp"]
    list_filter = ["metric"]
    search_fields = ["device__name", "metric"]
    date_hierarchy = "timestamp"
    list_select_related = ["device"]
    raw_id_fields = ["message", "device"]
