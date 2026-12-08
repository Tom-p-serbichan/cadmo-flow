from django import forms
from django.db.models import Q
from django.utils import timezone

from accounts.models import User
from plantation.access import visible_plots_for
from plantation.models import Plot
from tasks.access import visible_tasks_for
from tasks.models import WorkTask
from workers.models import Worker

from .models import HarvestRecord


class HarvestRecordForm(forms.ModelForm):
    workers = forms.ModelMultipleChoiceField(
        queryset=Worker.objects.none(),
        required=False,
        widget=forms.SelectMultiple(attrs={"size": 6}),
    )

    class Meta:
        model = HarvestRecord
        fields = (
            "harvest_date",
            "plot",
            "quantity",
            "quantity_unit",
            "quality_grade",
            "supervisor",
            "workers",
            "related_task",
            "remarks",
        )
        widgets = {
            "harvest_date": forms.DateInput(attrs={"type": "date"}),
            "quantity": forms.NumberInput(attrs={"min": "0.001", "step": "0.001"}),
            "remarks": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        plots = visible_plots_for(user)
        current_plot_id = self.instance.plot_id if self.instance.pk else None
        plot_scope = Q(is_active=True)
        if current_plot_id:
            plot_scope |= Q(pk=current_plot_id)
        self.fields["plot"].queryset = plots.filter(plot_scope).order_by(
            "name",
            "pk",
        )

        if user.role == User.Role.SUPERVISOR:
            self.fields.pop("supervisor")
            current_worker_ids = (
                list(self.instance.workers.values_list("pk", flat=True))
                if self.instance.pk
                else []
            )
            worker_scope = Q(
                employment_status=Worker.EmploymentStatus.ACTIVE,
                user__is_active=True,
                assigned_supervisor=user,
            )
            if current_worker_ids:
                worker_scope |= Q(pk__in=current_worker_ids)
            self.fields["workers"].queryset = Worker.objects.filter(
                worker_scope
            ).select_related("user").order_by(
                "user__first_name",
                "user__last_name",
                "user__username",
            )
        else:
            supervisor_scope = Q(role=User.Role.SUPERVISOR, is_active=True)
            if self.instance.pk and self.instance.supervisor_id:
                supervisor_scope |= Q(pk=self.instance.supervisor_id)
            self.fields["supervisor"].queryset = User.objects.filter(
                supervisor_scope
            ).order_by("first_name", "last_name", "username")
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
            self.fields["workers"].queryset = Worker.objects.filter(
                worker_scope
            ).select_related("user").order_by(
                "user__first_name",
                "user__last_name",
                "user__username",
            )

        current_task_id = self.instance.related_task_id if self.instance.pk else None
        task_scope = visible_tasks_for(user).filter(
            activity_type=WorkTask.ActivityType.HARVESTING,
            plot__in=plots,
        )
        if current_task_id:
            task_scope = visible_tasks_for(user).filter(
                Q(activity_type=WorkTask.ActivityType.HARVESTING)
                | Q(pk=current_task_id),
                plot__in=plots,
            )
        self.fields["related_task"].queryset = task_scope.select_related(
            "plot"
        ).order_by(
            "-start_date",
            "-pk",
        )
        self.fields["related_task"].label_from_instance = (
            lambda task: f"{task.task_code} · {task.title} · {task.plot.name}"
        )
        if self.instance.pk:
            self.fields["workers"].initial = list(
                self.instance.workers.values_list("pk", flat=True)
            )
        _style_fields(self)

    def clean(self):
        cleaned_data = super().clean()
        plot = cleaned_data.get("plot")
        task = cleaned_data.get("related_task")
        current_task_id = self.instance.related_task_id if self.instance.pk else None
        is_current_task = task and task.pk == current_task_id
        if plot and task and task.plot_id != plot.pk and not is_current_task:
            self.add_error(
                "related_task",
                "Select a harvesting task assigned to the selected plot.",
            )
        if (
            task
            and task.activity_type != WorkTask.ActivityType.HARVESTING
            and not is_current_task
        ):
            self.add_error("related_task", "Select a cardamom harvesting task.")
        if (
            self.user.role == User.Role.SUPERVISOR
            and task
            and task.assigned_supervisor_id != self.user.pk
        ):
            self.add_error(
                "related_task",
                "Select a harvesting task assigned to you.",
            )
        return cleaned_data


class HarvestFilterForm(forms.Form):
    search = forms.CharField(required=False, max_length=100)
    date_from = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    date_to = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    plot = forms.ModelChoiceField(
        queryset=Plot.objects.none(),
        required=False,
        empty_label="All plots",
    )
    month = forms.TypedChoiceField(
        required=False,
        coerce=int,
        choices=[
            ("", "All months"),
            (1, "January"),
            (2, "February"),
            (3, "March"),
            (4, "April"),
            (5, "May"),
            (6, "June"),
            (7, "July"),
            (8, "August"),
            (9, "September"),
            (10, "October"),
            (11, "November"),
            (12, "December"),
        ],
    )
    year = forms.IntegerField(
        required=False,
        min_value=1800,
        max_value=timezone.localdate().year,
        widget=forms.NumberInput(attrs={"min": 1800}),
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


class HarvestAnalyticsForm(forms.Form):
    date_from = forms.DateField(
        required=False,
        label="Report from",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    date_to = forms.DateField(
        required=False,
        label="Report to",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    compare_from = forms.DateField(
        required=False,
        label="Comparison from",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    compare_to = forms.DateField(
        required=False,
        label="Comparison to",
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style_fields(self)

    def clean(self):
        cleaned_data = super().clean()
        self._validate_range(
            cleaned_data,
            "date_from",
            "date_to",
            "Report end date cannot be before its start date.",
        )
        compare_from = cleaned_data.get("compare_from")
        compare_to = cleaned_data.get("compare_to")
        if bool(compare_from) != bool(compare_to):
            self.add_error(
                "compare_from" if not compare_from else "compare_to",
                "Enter both comparison dates.",
            )
        elif compare_from and compare_to and compare_to < compare_from:
            self.add_error(
                "compare_to",
                "Comparison end date cannot be before its start date.",
            )
        elif compare_from and compare_to and not (
            cleaned_data.get("date_from") and cleaned_data.get("date_to")
        ):
            self.add_error(
                "date_from",
                "Select a complete report period to compare.",
            )
            self.add_error(
                "date_to",
                "Select a complete report period to compare.",
            )
        return cleaned_data

    def _validate_range(self, cleaned_data, start_name, end_name, message):
        start = cleaned_data.get(start_name)
        end = cleaned_data.get(end_name)
        if start and end and end < start:
            self.add_error(end_name, message)


def _style_fields(form):
    for field in form.fields.values():
        if isinstance(field.widget, forms.Select):
            widget_class = "form-select"
        elif isinstance(field.widget, forms.SelectMultiple):
            widget_class = "form-select plantation-multi-select"
        else:
            widget_class = "form-control"
        field.widget.attrs["class"] = (
            f"{field.widget.attrs.get('class', '')} {widget_class}".strip()
        )
