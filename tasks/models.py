from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q

from workers.models import Worker


class WorkTask(models.Model):
    class ActivityType(models.TextChoices):
        HARVESTING = "harvesting", "Cardamom harvesting"
        WEEDING = "weeding", "Weeding"
        FERTILIZER = "fertilizer", "Fertilizer application"
        MAINTENANCE = "maintenance", "Plant maintenance"
        PRUNING = "pruning", "Pruning"
        CLEANING = "cleaning", "Plantation cleaning"
        IRRIGATION = "irrigation", "Irrigation"
        SOIL_PREPARATION = "soil_preparation", "Soil preparation"
        OTHER = "other", "Other"

    class Priority(models.TextChoices):
        LOW = "low", "Low"
        MEDIUM = "medium", "Medium"
        HIGH = "high", "High"
        URGENT = "urgent", "Urgent"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        IN_PROGRESS = "in_progress", "In Progress"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    title = models.CharField(max_length=150)
    activity_type = models.CharField(max_length=30, choices=ActivityType.choices)
    description = models.TextField(blank=True)
    assigned_supervisor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="supervised_tasks",
        limit_choices_to={"role": "supervisor"},
    )
    plot = models.ForeignKey(
        "plantation.Plot",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="work_tasks",
    )
    workers = models.ManyToManyField(
        Worker,
        through="TaskAssignment",
        related_name="work_tasks",
    )
    start_date = models.DateField()
    deadline = models.DateField()
    priority = models.CharField(
        max_length=10,
        choices=Priority.choices,
        default=Priority.MEDIUM,
    )
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.PENDING,
    )
    instructions = models.TextField(blank=True)
    estimated_duration_hours = models.DecimalField(
        max_digits=7,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="work_tasks_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("deadline", "start_date", "pk")
        constraints = [
            models.CheckConstraint(
                condition=Q(deadline__gte=F("start_date")),
                name="task_deadline_on_or_after_start",
            ),
            models.CheckConstraint(
                condition=Q(estimated_duration_hours__isnull=True)
                | Q(estimated_duration_hours__gte=0),
                name="task_duration_nonnegative",
            ),
        ]

    def __str__(self):
        return f"{self.task_code} - {self.title}"

    @property
    def task_code(self):
        if self.pk is None:
            return "Not assigned"
        return f"TSK-{self.pk:06d}"

    @property
    def is_overdue(self):
        from django.utils import timezone

        return (
            self.deadline < timezone.localdate()
            and self.status
            not in (self.Status.COMPLETED, self.Status.CANCELLED)
        )

    def clean(self):
        super().clean()
        errors = {}
        if (
            self.assigned_supervisor_id
            and self.assigned_supervisor.role != "supervisor"
        ):
            errors["assigned_supervisor"] = (
                "Select an account with the Supervisor role."
            )
        if self.start_date and self.deadline and self.deadline < self.start_date:
            errors["deadline"] = "The deadline cannot be before the start date."
        if self.plot_id and not self.plot.is_active:
            same_existing_plot = (
                self.pk
                and type(self).objects.filter(
                    pk=self.pk,
                    plot_id=self.plot_id,
                ).exists()
            )
            if not same_existing_plot:
                errors["plot"] = "New tasks must use an active plot."
        if errors:
            raise ValidationError(errors)


class TaskAssignment(models.Model):
    task = models.ForeignKey(
        WorkTask,
        on_delete=models.CASCADE,
        related_name="assignments",
    )
    worker = models.ForeignKey(
        Worker,
        on_delete=models.PROTECT,
        related_name="task_assignments",
    )
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("worker__user__first_name", "worker__user__last_name", "pk")
        constraints = [
            models.UniqueConstraint(
                fields=("task", "worker"),
                name="unique_worker_per_work_task",
            )
        ]

    def __str__(self):
        return f"{self.task.task_code} - {self.worker.worker_id}"


class TaskActivity(models.Model):
    class EventType(models.TextChoices):
        CREATED = "created", "Task created"
        STATUS_CHANGED = "status_changed", "Status changed"
        ASSIGNMENT_CHANGED = "assignment_changed", "Assignments changed"
        PROGRESS = "progress", "Progress update"
        COMPLETION_REQUESTED = "completion_requested", "Completion requested"

    task = models.ForeignKey(
        WorkTask,
        on_delete=models.CASCADE,
        related_name="activity",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="work_task_activity",
    )
    event_type = models.CharField(max_length=24, choices=EventType.choices)
    from_status = models.CharField(
        max_length=12,
        choices=WorkTask.Status.choices,
        blank=True,
    )
    to_status = models.CharField(
        max_length=12,
        choices=WorkTask.Status.choices,
        blank=True,
    )
    remarks = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-pk")

    def __str__(self):
        return f"{self.task.task_code} - {self.get_event_type_display()}"

    @property
    def from_status_label(self):
        return dict(WorkTask.Status.choices).get(self.from_status, "")

    @property
    def to_status_label(self):
        return dict(WorkTask.Status.choices).get(self.to_status, "")
