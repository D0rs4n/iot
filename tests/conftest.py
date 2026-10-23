"""Shared pytest fixtures: two users, a device with its API key, API clients."""

import base64

import pytest
from rest_framework.test import APIClient

from accounts.models import User
from devices.services import register_device

PASSWORD = "correct-horse-battery-staple"


def basic_auth(username, password=PASSWORD):
    """Value of an HTTP Basic Authorization header."""
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    return f"Basic {token}"


@pytest.fixture
def user(db):
    return User.objects.create_user("alice", password=PASSWORD)


@pytest.fixture
def other_user(db):
    return User.objects.create_user("bob", password=PASSWORD)


@pytest.fixture
def device_and_key(user):
    return register_device(user, "Greenhouse sensor", location="Greenhouse 2")


@pytest.fixture
def device(device_and_key):
    return device_and_key[0]


@pytest.fixture
def api_key(device_and_key):
    return device_and_key[1]


@pytest.fixture
def api_client():
    """An unauthenticated API client (what a device or a stranger uses)."""
    return APIClient()


@pytest.fixture
def alice_api(user):
    """An API client sending alice's username and password with Basic auth."""
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=basic_auth("alice"))
    return client


@pytest.fixture
def bob_api(other_user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=basic_auth("bob"))
    return client
