from decimal import Decimal

from django.conf import settings
from django.db import models

from workers.models import Worker


class Attendance(models.Model):
    class Status(models.TextChoices):
        PRESENT = "present", "Present"
        ABSENT = "absent", "Absent"
        HALF_DAY = "half_day", "Half Day"

    worker = models.ForeignKey(
        Worker,
        on_delete=models.PROTECT,
        related_name="attendance_records",
    )
    attendance_date = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices)
    remarks = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="attendance_records_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = [
            "-attendance_date",
            "worker__user__first_name",
            "worker__user__last_name",
        ]
        constraints = [
            models.UniqueConstraint(
                fields=("worker", "attendance_date"),
                name="unique_worker_attendance_per_date",
            )
        ]

    def __str__(self):
        return f"{self.worker} - {self.attendance_date} - {self.get_status_display()}"

    @property
    def working_days(self):
        if self.status == self.Status.PRESENT:
            return Decimal("1")
        if self.status == self.Status.HALF_DAY:
            return Decimal("0.5")
        return Decimal("0")
