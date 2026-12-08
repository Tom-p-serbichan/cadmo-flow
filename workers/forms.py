from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.db import transaction

from accounts.models import User

from .models import Worker


class WorkerFilterForm(forms.Form):
    search = forms.CharField(required=False, max_length=100)
    status = forms.ChoiceField(
        required=False,
        choices=[("", "All employment statuses"), *Worker.EmploymentStatus.choices],
    )


class WorkerAccountForm(UserCreationForm):
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    email = forms.EmailField(required=False)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "first_name", "last_name", "email")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"


class WorkerProfileForm(forms.ModelForm):
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    email = forms.EmailField(required=False)

    class Meta:
        model = Worker
        fields = (
            "first_name",
            "last_name",
            "email",
            "phone_number",
            "address",
            "joining_date",
            "daily_wage",
            "employment_status",
            "assigned_supervisor",
            "profile_photo",
        )
        widgets = {
            "address": forms.Textarea(attrs={"rows": 3}),
            "joining_date": forms.DateInput(attrs={"type": "date"}),
            "daily_wage": forms.NumberInput(attrs={"min": "0", "step": "0.01"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget_class = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            field.widget.attrs["class"] = widget_class
        self.fields["assigned_supervisor"].queryset = User.objects.filter(
            role=User.Role.SUPERVISOR,
            is_active=True,
        ).order_by("first_name", "last_name", "username")
        if self.instance and self.instance.pk:
            self.fields["first_name"].initial = self.instance.user.first_name
            self.fields["last_name"].initial = self.instance.user.last_name
            self.fields["email"].initial = self.instance.user.email

    def clean_profile_photo(self):
        photo = self.cleaned_data.get("profile_photo")
        if photo and photo.size > 5 * 1024 * 1024:
            raise forms.ValidationError("Profile photos must be 5 MB or smaller.")
        return photo

    def save(self, commit=True):
        worker = super().save(commit=False)
        worker.user.first_name = self.cleaned_data["first_name"]
        worker.user.last_name = self.cleaned_data["last_name"]
        worker.user.email = self.cleaned_data["email"]
        worker.user.is_active = (
            worker.employment_status == Worker.EmploymentStatus.ACTIVE
        )
        if commit:
            with transaction.atomic():
                worker.user.save(
                    update_fields=("first_name", "last_name", "email", "is_active")
                )
                worker.save()
                self.save_m2m()
        return worker
