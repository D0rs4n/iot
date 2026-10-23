"""Login, sign-up and logout pages, and the custom user model."""

from django.contrib.auth import get_user_model
from django.urls import reverse

from accounts.models import User
from tests.conftest import PASSWORD


def test_custom_user_model_is_active():
    assert get_user_model() is User


def test_login_page_renders(client, db):
    response = client.get(reverse("login"))
    assert response.status_code == 200
    assert b"Log in" in response.content


def test_login_with_username_and_password(client, user):
    response = client.post(reverse("login"), {"username": "alice", "password": PASSWORD})
    assert response.status_code == 302
    assert response.url == reverse("dashboard:home")


def test_login_with_wrong_password_shows_form_again(client, user):
    response = client.post(reverse("login"), {"username": "alice", "password": "wrong"})
    assert response.status_code == 200
    assert "_auth_user_id" not in client.session


def test_dashboard_requires_login(client, db):
    response = client.get(reverse("dashboard:home"))
    assert response.status_code == 302
    assert response.url.startswith(reverse("login"))


def test_sign_up_creates_user_and_logs_in(client, db):
    response = client.post(
        reverse("signup"),
        {"username": "carol", "password1": PASSWORD, "password2": PASSWORD},
    )
    assert response.status_code == 302
    assert User.objects.filter(username="carol").exists()
    assert client.session["_auth_user_id"] == str(User.objects.get(username="carol").pk)


def test_sign_up_rejects_weak_password(client, db):
    response = client.post(
        reverse("signup"), {"username": "carol", "password1": "123", "password2": "123"}
    )
    assert response.status_code == 200
    assert not User.objects.filter(username="carol").exists()


def test_logout_requires_post(client, user):
    client.force_login(user)
    assert client.get(reverse("logout")).status_code == 405
    response = client.post(reverse("logout"))
    assert response.status_code == 302
    assert "_auth_user_id" not in client.session
