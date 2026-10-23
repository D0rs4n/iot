from django.contrib.auth.forms import UserCreationForm

from .models import User


class SignUpForm(UserCreationForm):
    """Username plus password (typed twice). Used by the sign-up page and by
    POST /api/v1/auth/register/, so both apply the same rules."""

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ["username"]
