from django import forms
from django.db.models import Q

from accounts.models import User
from tasks.access import visible_tasks_for
from tasks.models import WorkTask
from workers.models import Worker

from .access import visible_plots_for
from .models import FertilizerApplication, MaintenanceActivity, Plot


class PlotForm(forms.ModelForm):
    class Meta:
        model = Plot
        fields = (
            "name",
            "area_acres",
            "soil_type",
            "cardamom_variety",
            "planting_date",
            "planting_year",
            "plant_count",
            "description",
            "is_active",
            "notes",
        )
        widgets = {
            "area_acres": forms.NumberInput(attrs={"min": "0.01", "step": "0.01"}),
            "planting_date": forms.DateInput(attrs={"type": "date"}),
            "planting_year": forms.NumberInput(attrs={"min": "1800", "step": "1"}),
            "plant_count": forms.NumberInput(attrs={"min": "0", "step": "1"}),
            "description": forms.Textarea(attrs={"rows": 3}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style_fields(self)


class PlotFilterForm(forms.Form):
    search = forms.CharField(required=False, max_length=100)
    status = forms.ChoiceField(
        required=False,
        choices=[
            ("", "All plot statuses"),
            ("active", "Active"),
            ("inactive", "Inactive"),
        ],
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style_fields(self)


class FertilizerApplicationForm(forms.ModelForm):
    class Meta:
        model = FertilizerApplication
        fields = (
            "plot",
            "fertilizer_name",
            "category",
            "quantity",
            "quantity_unit",
            "application_date",
            "application_method",
            "cost",
            "remarks",
        )
        widgets = {
            "quantity": forms.NumberInput(attrs={"min": "0.001", "step": "0.001"}),
            "application_date": forms.DateInput(attrs={"type": "date"}),
            "cost": forms.NumberInput(attrs={"min": "0", "step": "0.01"}),
            "remarks": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        plot_scope = visible_plots_for(user)
        current_plot_id = self.instance.plot_id if self.instance.pk else None
        available_plots = plot_scope.filter(is_active=True)
        if current_plot_id:
            available_plots = plot_scope.filter(
                Q(is_active=True) | Q(pk=current_plot_id)
            )
        self.fields["plot"].queryset = available_plots.order_by("name", "pk")
        _style_fields(self)


class FertilizerFilterForm(forms.Form):
    plot = forms.ModelChoiceField(
        queryset=Plot.objects.none(),
        required=False,
        empty_label="All plots",
    )
    date_from = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    date_to = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["plot"].queryset = visible_plots_for(user).order_by("name")
        _style_fields(self)

    def clean(self):
        cleaned_data = super().clean()
        date_from = cleaned_data.get("date_from")
        date_to = cleaned_data.get("date_to")
        if date_from and date_to and date_to < date_from:
            self.add_error("date_to", "End date cannot be before start date.")
        return cleaned_data


class MaintenanceActivityForm(forms.ModelForm):
    class Meta:
        model = MaintenanceActivity
        fields = (
            "plot",
            "activity_type",
            "activity_date",
            "description",
            "workers",
            "related_task",
            "cost",
            "remarks",
        )
        widgets = {
            "activity_date": forms.DateInput(attrs={"type": "date"}),
            "description": forms.Textarea(attrs={"rows": 3}),
            "cost": forms.NumberInput(attrs={"min": "0", "step": "0.01"}),
            "remarks": forms.Textarea(attrs={"rows": 3}),
            "workers": forms.SelectMultiple(attrs={"size": 6}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        plots = visible_plots_for(user)
        current_plot_id = self.instance.plot_id if self.instance.pk else None
        available_plots = plots.filter(is_active=True)
        if current_plot_id:
            available_plots = plots.filter(
                Q(is_active=True) | Q(pk=current_plot_id)
            )
        self.fields["plot"].queryset = available_plots.order_by("name", "pk")

        selected_plot_id = (
            self.data.get(self.add_prefix("plot"))
            if self.is_bound
            else current_plot_id
        )
        if not selected_plot_id and self.initial.get("plot"):
            selected_plot_id = self.initial["plot"]
        if selected_plot_id:
            selected_plot_id = getattr(selected_plot_id, "pk", selected_plot_id)
            try:
                selected_plot_id = int(selected_plot_id)
            except (TypeError, ValueError):
                selected_plot_id = None
        task_scope = visible_tasks_for(user)
        if selected_plot_id and plots.filter(pk=selected_plot_id).exists():
            task_scope = task_scope.filter(plot_id=selected_plot_id)
        else:
            task_scope = task_scope.none()
        self.fields["related_task"].queryset = task_scope.order_by(
            "-start_date",
            "-pk",
        )

        current_worker_ids = (
            self.instance.workers.values_list("pk", flat=True)
            if self.instance.pk
            else ()
        )
        worker_scope = Q(
            employment_status=Worker.EmploymentStatus.ACTIVE,
            user__is_active=True,
        )
        if current_worker_ids:
            worker_scope |= Q(pk__in=current_worker_ids)
        if user.role == User.Role.SUPERVISOR:
            worker_scope &= Q(assigned_supervisor=user) | Q(
                pk__in=current_worker_ids
            )
        self.fields["workers"].queryset = Worker.objects.filter(
            worker_scope
        ).select_related("user").order_by(
            "user__first_name",
            "user__last_name",
            "user__username",
        )
        _style_fields(self)


class MaintenanceFilterForm(forms.Form):
    plot = forms.ModelChoiceField(
        queryset=Plot.objects.none(),
        required=False,
        empty_label="All plots",
    )
    activity_type = forms.ChoiceField(
        required=False,
        choices=[
            ("", "All activity types"),
            *MaintenanceActivity.ActivityType.choices,
        ],
    )
    date_from = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    date_to = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["plot"].queryset = visible_plots_for(user).order_by("name")
        _style_fields(self)

    def clean(self):
        cleaned_data = super().clean()
        date_from = cleaned_data.get("date_from")
        date_to = cleaned_data.get("date_to")
        if date_from and date_to and date_to < date_from:
            self.add_error("date_to", "End date cannot be before start date.")
        return cleaned_data


def _style_fields(form):
    for field in form.fields.values():
        if isinstance(field.widget, forms.Select):
            widget_class = "form-select"
        elif isinstance(field.widget, forms.SelectMultiple):
            widget_class = "form-select plantation-multi-select"
        elif isinstance(field.widget, forms.CheckboxInput):
            widget_class = "form-check-input"
        else:
            widget_class = "form-control"
        existing_class = field.widget.attrs.get("class", "")
        field.widget.attrs["class"] = f"{existing_class} {widget_class}".strip()
