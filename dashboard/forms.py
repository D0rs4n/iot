from django import forms

from devices.models import Device


class DeviceForm(forms.ModelForm):
    """Register or edit a device. The API key is never part of this form."""

    class Meta:
        model = Device
        fields = ["name", "location", "description"]
        help_texts = {
            "name": "Something you will recognise, e.g. Greenhouse sensor.",
            "location": "Optional. Where the device is installed.",
            "description": "Optional. What it measures, hardware, notes.",
        }
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}
