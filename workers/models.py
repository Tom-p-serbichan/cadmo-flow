from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


class Worker(models.Model):
    class EmploymentStatus(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="worker_profile",
    )
    phone_number = models.CharField(max_length=30)
    address = models.TextField(blank=True)
    joining_date = models.DateField(default=timezone.localdate)
    daily_wage = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)],
    )
    employment_status = models.CharField(
        max_length=10,
        choices=EmploymentStatus.choices,
        default=EmploymentStatus.ACTIVE,
    )
    assigned_supervisor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="managed_workers",
        limit_choices_to={"role": "supervisor"},
    )
    profile_photo = models.ImageField(
        upload_to="workers/photos/",
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["user__first_name", "user__last_name", "user__username", "pk"]

    def __str__(self):
        return f"{self.worker_id} - {self.user.get_full_name() or self.user.username}"

    @property
    def worker_id(self):
        if self.pk is None:
            return "Not assigned"
        return f"WRK-{self.pk:06d}"

    def clean(self):
        super().clean()
        errors = {}
        if self.user_id and self.user.role != "worker":
            errors["user"] = "A worker profile must be linked to a Worker account."
        if self.assigned_supervisor_id and self.assigned_supervisor.role != "supervisor":
            errors["assigned_supervisor"] = "Select an account with the Supervisor role."
        if self.user_id and self.user_id == self.assigned_supervisor_id:
            errors["assigned_supervisor"] = "A worker cannot be their own supervisor."
        if errors:
            raise ValidationError(errors)
