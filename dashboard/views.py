from django.contrib.auth.decorators import login_required
from django.shortcuts import render


@login_required
def home(request):
    """The user's devices."""
    devices = request.user.devices.all()
    return render(request, "dashboard/home.html", {"devices": devices})
