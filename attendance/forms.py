from datetime import datetime

from django import forms
from django.utils import timezone

from workers.models import Worker

from .models import Attendance


class AttendanceDateForm(forms.Form):
    attendance_date = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )


class AttendanceEntryForm(forms.Form):
    worker_id = forms.IntegerField(widget=forms.HiddenInput)
    status = forms.ChoiceField(
        required=True,
        choices=[("", "Select status"), *Attendance.Status.choices],
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    remarks = forms.CharField(
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Optional remarks",
                "maxlength": "500",
            }
        ),
    )


class AttendanceEditForm(forms.ModelForm):
    class Meta:
        model = Attendance
        fields = ("status", "remarks")
        widgets = {
            "remarks": forms.Textarea(
                attrs={"rows": 4, "class": "form-control", "maxlength": "500"}
            ),
        }


class AttendanceHistoryFilterForm(forms.Form):
    date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )
    worker = forms.ModelChoiceField(
        required=False,
        queryset=Worker.objects.none(),
        empty_label="All workers",
    )
    status = forms.ChoiceField(
        required=False,
        choices=[("", "All statuses"), *Attendance.Status.choices],
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    month = forms.CharField(
        required=False,
        widget=forms.DateInput(attrs={"type": "month", "class": "form-control"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["worker"].widget.attrs["class"] = "form-select"

    def clean_month(self):
        value = self.cleaned_data["month"]
        if not value:
            return None
        try:
            return datetime.strptime(value, "%Y-%m").date()
        except ValueError as exc:
            raise forms.ValidationError("Enter a valid month.") from exc


class MonthlyAttendanceForm(forms.Form):
    worker = forms.ModelChoiceField(
        queryset=Worker.objects.none(),
        empty_label="Select a worker",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    month = forms.CharField(
        widget=forms.DateInput(attrs={"type": "month", "class": "form-control"}),
        initial=timezone.localdate().strftime("%Y-%m"),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["worker"].queryset = Worker.objects.select_related("user").order_by(
            "user__first_name",
            "user__last_name",
            "user__username",
        )

    def clean_month(self):
        value = self.cleaned_data["month"]
        try:
            return datetime.strptime(value, "%Y-%m").date()
        except ValueError as exc:
            raise forms.ValidationError("Select a valid month.") from exc
