"""REST endpoints for people: sign up and "who am I"."""

from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .forms import SignUpForm
from .models import User


class UserSerializer(serializers.ModelSerializer):
    device_count = serializers.IntegerField(source="devices.count", read_only=True)

    class Meta:
        model = User
        fields = ["id", "username", "date_joined", "device_count"]


class RegisterView(APIView):
    """POST /api/v1/auth/register/  {"username": "...", "password": "..."}

    Public. Reuses the sign-up form, so the API and the web page enforce the
    same username and password rules.
    """

    authentication_classes = []  # public, and no session means no CSRF check
    permission_classes = [AllowAny]

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        password = data.get("password", "")
        form_data = {
            "username": data.get("username", ""),
            "password1": password,
            "password2": password,
        }
        form = SignUpForm(data=form_data)
        if not form.is_valid():
            details = {}
            for field, errors in form.errors.items():
                # The form has two password fields; the API has one.
                name = "password" if field in ("password1", "password2") else field
                details.setdefault(name, []).extend(errors)
            raise ValidationError(details)
        user = form.save()
        return Response(UserSerializer(user).data, status=201)


class MeView(APIView):
    """GET /api/v1/auth/me/: the authenticated user."""

    def get(self, request):
        return Response(UserSerializer(request.user).data)
