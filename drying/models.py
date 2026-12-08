from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from harvest.models import HarvestRecord, HarvestQuantityUnit

from .quantities import (
    GRAMS_PER_KILOGRAM,
    dried_quantity_in_grams,
    grams_in_dried_unit,
    harvest_quantity_in_grams,
)


class DryingStatus(models.TextChoices):
    NOT_STARTED = "not_started", "Not Started"
    IN_PROGRESS = "in_progress", "In Progress"
    COMPLETED = "completed", "Completed"


class DryingMethod(models.TextChoices):
    MACHINE = "machine", "Machine drying"


class DriedQuantityUnit(models.TextChoices):
    GRAM = "g", "Grams"
    KILOGRAM = "kg", "Kilograms"


class StockStatus(models.TextChoices):
    AVAILABLE = "available", "Available"
    PARTIALLY_SOLD = "partially_sold", "Partially Sold"
    FULLY_SOLD = "fully_sold", "Fully Sold"


class DryingRecord(models.Model):
    Status = DryingStatus
    Method = DryingMethod
    QuantityUnit = DriedQuantityUnit
    StockStatus = StockStatus

    harvest_record = models.OneToOneField(
        HarvestRecord,
        on_delete=models.PROTECT,
        related_name="drying_record",
    )
    fresh_quantity = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    fresh_quantity_unit = models.CharField(
        max_length=8,
        choices=HarvestQuantityUnit.choices,
    )
    drying_method = models.CharField(
        max_length=20,
        choices=DryingMethod.choices,
        default=DryingMethod.MACHINE,
    )
    machine_identifier = models.CharField(max_length=100, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    dried_quantity = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    dried_quantity_unit = models.CharField(
        max_length=2,
        choices=DriedQuantityUnit.choices,
        default=DriedQuantityUnit.KILOGRAM,
    )
    status = models.CharField(
        max_length=12,
        choices=DryingStatus.choices,
        default=DryingStatus.NOT_STARTED,
    )
    remarks = models.TextField(blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="drying_records_created",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="drying_records_updated",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=Q(fresh_quantity__gt=Decimal("0")),
                name="drying_fresh_quantity_positive",
            ),
            models.CheckConstraint(
                condition=Q(fresh_quantity_unit__in=("g", "kg", "tonne")),
                name="drying_fresh_unit_convertible",
            ),
            models.CheckConstraint(
                condition=Q(dried_quantity__isnull=True)
                | Q(dried_quantity__gt=Decimal("0")),
                name="drying_dried_quantity_positive",
            ),
            models.CheckConstraint(
                condition=Q(dried_quantity_unit__in=("g", "kg")),
                name="drying_output_unit_valid",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        status=DryingStatus.NOT_STARTED,
                        started_at__isnull=True,
                        completed_at__isnull=True,
                        dried_quantity__isnull=True,
                    )
                    | Q(
                        status=DryingStatus.IN_PROGRESS,
                        started_at__isnull=False,
                        completed_at__isnull=True,
                        dried_quantity__isnull=True,
                    )
                    | Q(
                        status=DryingStatus.COMPLETED,
                        started_at__isnull=False,
                        completed_at__isnull=False,
                        dried_quantity__isnull=False,
                    )
                ),
                name="drying_status_fields_consistent",
            ),
        ]

    def __str__(self):
        return f"{self.drying_code} - {self.harvest_record.harvest_code}"

    @property
    def drying_code(self):
        if self.pk is None:
            return "Not assigned"
        return f"DRY-{self.pk:06d}"

    @property
    def fresh_quantity_grams(self):
        return harvest_quantity_in_grams(
            self.fresh_quantity,
            self.fresh_quantity_unit,
        )

    @property
    def dried_quantity_grams(self):
        if self.status != DryingStatus.COMPLETED or self.dried_quantity is None:
            return Decimal("0")
        return dried_quantity_in_grams(
            self.dried_quantity,
            self.dried_quantity_unit,
        )

    @property
    def weight_loss_grams(self):
        if self.status != DryingStatus.COMPLETED:
            return None
        return self.fresh_quantity_grams - self.dried_quantity_grams

    @property
    def weight_loss_kg(self):
        weight_loss = self.weight_loss_grams
        if weight_loss is None:
            return None
        return (weight_loss / GRAMS_PER_KILOGRAM).quantize(
            Decimal("0.001"),
            rounding=ROUND_HALF_UP,
        )

    @property
    def yield_percentage(self):
        if self.status != DryingStatus.COMPLETED:
            return None
        return (
            self.dried_quantity_grams
            / self.fresh_quantity_grams
            * Decimal("100")
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    @property
    def quantity_sold_grams(self):
        return sum(
            (sale.quantity_sold_grams for sale in self.sales.all()),
            Decimal("0"),
        )

    @property
    def available_quantity_grams(self):
        return self.dried_quantity_grams - self.quantity_sold_grams

    @property
    def available_quantity(self):
        if self.status != DryingStatus.COMPLETED:
            return Decimal("0")
        return grams_in_dried_unit(
            self.available_quantity_grams,
            self.dried_quantity_unit,
        )

    @property
    def stock_status(self):
        if self.quantity_sold_grams == Decimal("0"):
            return StockStatus.AVAILABLE
        if self.available_quantity_grams == Decimal("0"):
            return StockStatus.FULLY_SOLD
        return StockStatus.PARTIALLY_SOLD

    def clean(self):
        super().clean()
        errors = {}
        if self.harvest_record_id:
            harvest = self.harvest_record
            if (
                not self.pk
                and harvest.quantity_unit == HarvestRecord.QuantityUnit.BAG
            ):
                errors["harvest_record"] = (
                    "This harvest uses bags and has no recorded weight "
                    "conversion. Record its weight in grams, kilograms, or "
                    "tonnes before creating a drying batch."
                )
            elif self.pk:
                previous = type(self).objects.filter(pk=self.pk).values(
                    "fresh_quantity",
                    "fresh_quantity_unit",
                ).first()
                if previous and (
                    self.fresh_quantity != previous["fresh_quantity"]
                    or self.fresh_quantity_unit
                    != previous["fresh_quantity_unit"]
                ):
                    errors["fresh_quantity"] = (
                        "The fresh-harvest snapshot cannot be changed."
                    )
            elif (
                self.fresh_quantity != harvest.quantity
                or self.fresh_quantity_unit != harvest.quantity_unit
            ):
                errors["fresh_quantity"] = (
                    "The complete harvest quantity must be sent for drying."
                )
        if self.started_at and self.started_at > timezone.now():
            errors["started_at"] = "Drying start time cannot be in the future."
        if self.completed_at and self.completed_at > timezone.now():
            errors["completed_at"] = (
                "Drying completion time cannot be in the future."
            )
        if self.status == DryingStatus.NOT_STARTED:
            if self.started_at or self.completed_at or self.dried_quantity is not None:
                errors["status"] = (
                    "Not Started records cannot have drying times or a final weight."
                )
        elif self.status == DryingStatus.IN_PROGRESS:
            if not self.started_at:
                errors["started_at"] = (
                    "Enter the start date and time for an in-progress batch."
                )
            if self.completed_at or self.dried_quantity is not None:
                errors["status"] = (
                    "In-progress records cannot have a completion time or final weight."
                )
        elif self.status == DryingStatus.COMPLETED:
            if not self.started_at:
                errors["started_at"] = (
                    "Enter the start date and time before completing a batch."
                )
            if not self.completed_at:
                errors["completed_at"] = (
                    "Enter the completion date and time for a completed batch."
                )
            if self.dried_quantity is None:
                errors["dried_quantity"] = (
                    "Enter the final dried quantity to complete the batch."
                )
            elif self.dried_quantity_unit in DriedQuantityUnit.values:
                try:
                    dried_grams = dried_quantity_in_grams(
                        self.dried_quantity,
                        self.dried_quantity_unit,
                    )
                    fresh_grams = self.fresh_quantity_grams
                    if dried_grams > fresh_grams:
                        errors["dried_quantity"] = (
                            "Dried quantity cannot exceed the fresh quantity."
                        )
                except ValueError:
                    errors["dried_quantity_unit"] = (
                        "Select a supported dried quantity unit."
                    )
            if (
                self.started_at
                and self.completed_at
                and self.completed_at < self.started_at
            ):
                errors["completed_at"] = (
                    "Completion time cannot be before the start time."
                )

        if self.pk:
            previous_status = (
                type(self).objects.filter(pk=self.pk)
                .values_list("status", flat=True)
                .first()
            )
            if (
                previous_status == DryingStatus.COMPLETED
                and self.status != DryingStatus.COMPLETED
            ):
                errors["status"] = (
                    "Completed drying records cannot be reopened."
                )
            if (
                previous_status == DryingStatus.COMPLETED
                and self.status == DryingStatus.COMPLETED
                and self.dried_quantity is not None
                and self.dried_quantity_unit in DriedQuantityUnit.values
                and self.dried_quantity_grams < self.quantity_sold_grams
            ):
                errors["dried_quantity"] = (
                    "Dried quantity cannot be lower than the amount already sold."
                )
        if errors:
            raise ValidationError(errors)
