"""Settings for the automated tests (pytest uses these via pyproject.toml).

They are the normal settings with three test-only changes, so the suite runs
from a fresh clone without a .env file.
"""

import os

# A throwaway key: settings.py refuses to start without one when DEBUG is off.
os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-secret-key-not-for-real-use")

from .settings import *  # noqa: E402, F403

# Tests render templates without running collectstatic first.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

# A fast hasher keeps user creation in tests quick. Never use this in production.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# Serve static files straight from static/ (as in development) instead of
# expecting a collected STATIC_ROOT.
WHITENOISE_AUTOREFRESH = True
