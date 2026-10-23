"""Device registration and key rotation, shared by the REST API, the web UI
and the admin so the key-handling rules live in one place."""

from django.db import transaction

from .models import Device


@transaction.atomic
def register_device(owner, name, description="", location=""):
    """Create a device for owner. Returns (device, api_key); show the key once."""
    device = Device(owner=owner, name=name, description=description, location=location)
    api_key = device.set_new_api_key()
    device.save()
    return device, api_key


@transaction.atomic
def rotate_api_key(device):
    """Give device a new key. The old key stops working as soon as this returns."""
    api_key = device.set_new_api_key()
    device.save(update_fields=["api_key_hash", "api_key_prefix"])
    return api_key
