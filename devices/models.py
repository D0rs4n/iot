import hashlib
import hmac
import secrets
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

# Every device API key starts with this, so a leaked key is easy to recognise
# (for example by secret scanners) and never confused with a password.
API_KEY_PREFIX = "dk_"

# How many leading characters of the key are kept in clear text, so users can
# tell their keys apart ("dk_Xa81fQ…") without the platform storing the key.
DISPLAY_PREFIX_LENGTH = 10


def generate_api_key():
    """Return a new random API key: the prefix plus 32 random bytes (base64url)."""
    return API_KEY_PREFIX + secrets.token_urlsafe(32)


def hash_api_key(api_key):
    """SHA-256 hex digest of a key. Keys are long and random, so a fast hash is enough."""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


class Protocol(models.TextChoices):
    """The application protocols a device can use to send telemetry."""

    HTTP = "http", "HTTP"
    MQTT = "mqtt", "MQTT"


class Device(models.Model):
    """A registered end device. Each one has its own API key."""

    class Status(models.TextChoices):
        ONLINE = "online", "Online"
        OFFLINE = "offline", "Offline"
        NEVER_SEEN = "never_seen", "Never seen"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="devices"
    )
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    location = models.CharField(max_length=200, blank=True)

    # Only a hash of the key is stored; the full key is shown to the user once.
    api_key_hash = models.CharField(max_length=64, editable=False)
    api_key_prefix = models.CharField(max_length=DISPLAY_PREFIX_LENGTH, editable=False)

    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    last_protocol = models.CharField(max_length=4, choices=Protocol.choices, blank=True)

    class Meta:
        ordering = ["name", "created_at"]

    def __str__(self):
        return self.name

    def set_new_api_key(self):
        """Replace the device's key and return the new full key.

        The caller must save the device and show the returned key to the user:
        after this call only its hash and display prefix exist.
        """
        api_key = generate_api_key()
        self.api_key_hash = hash_api_key(api_key)
        self.api_key_prefix = api_key[:DISPLAY_PREFIX_LENGTH]
        return api_key

    def check_api_key(self, api_key):
        """True if api_key belongs to this device (constant-time comparison)."""
        return hmac.compare_digest(self.api_key_hash, hash_api_key(api_key))

    @property
    def status(self):
        """Online if the device sent data within settings.DEVICE_ONLINE_WINDOW."""
        if self.last_seen_at is None:
            return self.Status.NEVER_SEEN
        if timezone.now() - self.last_seen_at <= settings.DEVICE_ONLINE_WINDOW:
            return self.Status.ONLINE
        return self.Status.OFFLINE

    @property
    def status_label(self):
        return self.Status(self.status).label
