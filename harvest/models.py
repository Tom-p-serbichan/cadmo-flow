from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from plantation.models import Plot
from workers.models import Worker


class HarvestQuantityUnit(models.TextChoices):
    GRAM = "g", "Grams"
    KILOGRAM = "kg", "Kilograms"
    TONNE = "tonne", "Tonnes"
    BAG = "bag", "Bags"


class HarvestRecord(models.Model):
    QuantityUnit = HarvestQuantityUnit

    harvest_date = models.DateField()
    plot = models.ForeignKey(
        Plot,
        on_delete=models.PROTECT,
        related_name="harvest_records",
    )
    quantity = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    quantity_unit = models.CharField(
        max_length=8,
        choices=HarvestQuantityUnit.choices,
    )
    quality_grade = models.CharField(max_length=100)
    supervisor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="supervised_harvest_records",
        limit_choices_to={"role": "supervisor"},
    )
    workers = models.ManyToManyField(
        Worker,
        blank=True,
        related_name="harvest_records",
    )
    related_task = models.ForeignKey(
        "tasks.WorkTask",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="harvest_records",
    )
    remarks = models.TextField(blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="harvest_records_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-harvest_date", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=Decimal("0")),
                name="harvest_quantity_positive",
            ),
            models.CheckConstraint(
                condition=Q(
                    quantity_unit__in=[
                        unit for unit, _label in HarvestQuantityUnit.choices
                    ]
                ),
                name="harvest_quantity_unit_valid",
            ),
            models.CheckConstraint(
                condition=~Q(quality_grade=""),
                name="harvest_quality_required",
            ),
        ]

    def __str__(self):
        return f"{self.harvest_code} - {self.plot.name}"

    @property
    def harvest_code(self):
        if self.pk is None:
            return "Not assigned"
        return f"HRV-{self.pk:06d}"

    def clean(self):
        super().clean()
        errors = {}
        if self.harvest_date and self.harvest_date > timezone.localdate():
            errors["harvest_date"] = "Harvest date cannot be in the future."
        if (
            self.supervisor_id
            and self.supervisor.role != "supervisor"
        ):
            errors["supervisor"] = (
                "Select an account with the Supervisor role."
            )
        if self.plot_id and not self.plot.is_active:
            existing_plot = (
                self.pk
                and type(self).objects.filter(
                    pk=self.pk,
                    plot_id=self.plot_id,
                ).exists()
            )
            if not existing_plot:
                errors["plot"] = "New harvest records require an active plot."
        if self.related_task_id:
            same_existing_task = (
                self.pk
                and type(self).objects.filter(
                    pk=self.pk,
                    related_task_id=self.related_task_id,
                ).exists()
            )
            if self.related_task.plot_id != self.plot_id:
                if not same_existing_task:
                    errors["related_task"] = (
                        "The related task must belong to the selected plot."
                    )
            if (
                self.related_task.activity_type != "harvesting"
                and not same_existing_task
            ):
                errors["related_task"] = "Select a cardamom harvesting task."
        if errors:
            raise ValidationError(errors)
