from django import forms
from django.db.models import Q

from accounts.models import User
from plantation.models import Plot
from workers.models import Worker

from .models import WorkTask


class TaskFilterForm(forms.Form):
    search = forms.CharField(required=False, max_length=100)
    status = forms.ChoiceField(
        required=False,
        choices=[
            ("", "All statuses"),
            ("overdue", "Overdue"),
            *WorkTask.Status.choices,
        ],
    )
    activity_type = forms.ChoiceField(
        required=False,
        choices=[("", "All activities"), *WorkTask.ActivityType.choices],
    )
    priority = forms.ChoiceField(
        required=False,
        choices=[("", "All priorities"), *WorkTask.Priority.choices],
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style_fields(self)


class WorkTaskForm(forms.ModelForm):
    workers = forms.ModelMultipleChoiceField(
        queryset=Worker.objects.none(),
        widget=forms.SelectMultiple(attrs={"size": 7}),
        help_text="Use Ctrl (Windows) or Command (Mac) to select multiple workers.",
    )

    class Meta:
        model = WorkTask
        fields = (
            "title",
            "activity_type",
            "description",
            "plot",
            "assigned_supervisor",
            "start_date",
            "deadline",
            "priority",
            "status",
            "instructions",
            "estimated_duration_hours",
        )
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3}),
            "instructions": forms.Textarea(attrs={"rows": 3}),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "deadline": forms.DateInput(attrs={"type": "date"}),
            "estimated_duration_hours": forms.NumberInput(
                attrs={"min": "0", "step": "0.25"}
            ),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        current_worker_ids = (
            self.instance.assignments.values_list("worker_id", flat=True)
            if self.instance.pk
            else ()
        )
        worker_scope = Q(
            employment_status=Worker.EmploymentStatus.ACTIVE,
            user__is_active=True,
        )
        if current_worker_ids:
            worker_scope |= Q(pk__in=current_worker_ids)
        workers = Worker.objects.filter(worker_scope).select_related(
            "user",
            "assigned_supervisor",
        )
        if user.role == User.Role.SUPERVISOR:
            workers = workers.filter(
                Q(assigned_supervisor=user) | Q(pk__in=current_worker_ids)
            )
            self.fields.pop("assigned_supervisor")
            visible_plots = Plot.objects.filter(
                work_tasks__assigned_supervisor=user
            ).distinct()
        else:
            self.fields["assigned_supervisor"].queryset = User.objects.filter(
                role=User.Role.SUPERVISOR,
                is_active=True,
            ).order_by("first_name", "last_name", "username")
            visible_plots = Plot.objects.all()
        current_plot_id = self.instance.plot_id if self.instance.pk else None
        plot_scope = Q(is_active=True)
        if current_plot_id:
            plot_scope |= Q(pk=current_plot_id)
        self.fields["plot"].queryset = visible_plots.filter(plot_scope).order_by(
            "name",
            "pk",
        )
        if not self.instance.pk:
            self.fields.pop("status")
        self.fields["workers"].queryset = workers.order_by(
            "user__first_name",
            "user__last_name",
            "user__username",
        )
        if self.instance.pk:
            self.fields["workers"].initial = list(current_worker_ids)
        _style_fields(self)

    def clean(self):
        cleaned_data = super().clean()
        start_date = cleaned_data.get("start_date")
        deadline = cleaned_data.get("deadline")
        if start_date and deadline and deadline < start_date:
            self.add_error("deadline", "The deadline cannot be before the start date.")

        selected_workers = cleaned_data.get("workers")
        if selected_workers is not None and not selected_workers.exists():
            self.add_error("workers", "Assign at least one worker to this task.")

        status = cleaned_data.get("status")
        if (
            self.instance.pk
            and self.instance.status
            in (WorkTask.Status.COMPLETED, WorkTask.Status.CANCELLED)
            and status != self.instance.status
        ):
            self.add_error(
                "status",
                "Completed and cancelled tasks cannot be reopened.",
            )
        return cleaned_data


class TaskProgressForm(forms.Form):
    status = forms.ChoiceField()
    remarks = forms.CharField(
        required=False,
        max_length=1000,
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    def __init__(self, *args, task, **kwargs):
        super().__init__(*args, **kwargs)
        self.task = task
        allowed_statuses = []
        if task.status == WorkTask.Status.PENDING:
            allowed_statuses = [
                (WorkTask.Status.IN_PROGRESS, "Mark in progress")
            ]
        elif task.status == WorkTask.Status.IN_PROGRESS:
            allowed_statuses = [
                (WorkTask.Status.IN_PROGRESS, "Keep in progress"),
                (WorkTask.Status.COMPLETED, "Verify completed"),
            ]
        self.fields["status"].choices = allowed_statuses
        if not self.is_bound and allowed_statuses:
            self.initial.setdefault("status", allowed_statuses[0][0])
        _style_fields(self)

    def clean_status(self):
        status = self.cleaned_data["status"]
        allowed_statuses = dict(self.fields["status"].choices)
        if status not in allowed_statuses:
            raise forms.ValidationError("This status change is not allowed.")
        return status

    def clean(self):
        cleaned_data = super().clean()
        if (
            cleaned_data.get("status") == self.task.status
            and not cleaned_data.get("remarks", "").strip()
        ):
            raise forms.ValidationError(
                "Add a progress remark or change the task status."
            )
        return cleaned_data


class WorkerTaskUpdateForm(forms.Form):
    remarks = forms.CharField(
        max_length=1000,
        widget=forms.Textarea(
            attrs={"rows": 3, "placeholder": "Share a progress update"}
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style_fields(self)


def _style_fields(form):
    for field in form.fields.values():
        if isinstance(field.widget, forms.Select):
            widget_class = "form-select"
        elif isinstance(field.widget, forms.SelectMultiple):
            widget_class = "form-select task-worker-select"
        else:
            widget_class = "form-control"
        existing_class = field.widget.attrs.get("class", "")
        field.widget.attrs["class"] = f"{existing_class} {widget_class}".strip()
