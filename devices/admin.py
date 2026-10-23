from django.contrib import admin, messages

from .models import Device
from .services import rotate_api_key


@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    list_display = ["name", "owner", "status_label", "last_seen_at", "last_protocol", "is_active"]
    list_filter = ["is_active", "last_protocol"]
    search_fields = ["name", "location", "id", "owner__username"]
    readonly_fields = [
        "id",
        "api_key_prefix",
        "created_at",
        "last_seen_at",
        "last_protocol",
    ]
    actions = ["rotate_keys"]

    def save_model(self, request, obj, form, change):
        # A device added through the admin needs a key like any other device.
        if not change:
            api_key = obj.set_new_api_key()
            messages.warning(request, f"API key for {obj.name}: {api_key} (shown only once)")
        super().save_model(request, obj, form, change)

    @admin.action(description="Rotate API key of selected devices")
    def rotate_keys(self, request, queryset):
        for device in queryset:
            api_key = rotate_api_key(device)
            messages.warning(request, f"New API key for {device.name}: {api_key} (shown only once)")
