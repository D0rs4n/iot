from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """The platform's user (a person, never a device).

    It adds nothing to Django's AbstractUser yet. Using a custom model from the
    first migration means fields can be added later without a painful switch.
    """
