from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from workers.models import Worker


class Plot(models.Model):
    name = models.CharField(max_length=100, unique=True)
    area_acres = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    soil_type = models.CharField(max_length=80)
    cardamom_variety = models.CharField(max_length=100)
    planting_date = models.DateField(null=True, blank=True)
    planting_year = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1800)],
    )
    plant_count = models.PositiveIntegerField(null=True, blank=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="plantation_plots_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("name", "pk")
        constraints = [
            models.CheckConstraint(
                condition=Q(area_acres__gt=Decimal("0")),
                name="plantation_plot_area_positive",
            )
        ]

    def __str__(self):
        return f"{self.plot_code} - {self.name}"

    @property
    def plot_code(self):
        if self.pk is None:
            return "Not assigned"
        return f"PLT-{self.pk:06d}"

    def clean(self):
        super().clean()
        errors = {}
        today = timezone.localdate()
        if self.planting_date and self.planting_date > today:
            errors["planting_date"] = "Planting date cannot be in the future."
        if self.planting_year and self.planting_year > today.year:
            errors["planting_year"] = "Planting year cannot be in the future."
        if not self.planting_date and not self.planting_year:
            errors["planting_date"] = (
                "Enter a planting date or planting year."
            )
        if (
            self.planting_date
            and self.planting_year
            and self.planting_date.year != self.planting_year
        ):
            errors["planting_year"] = (
                "Planting year must match the planting date."
            )
        if errors:
            raise ValidationError(errors)


class FertilizerApplication(models.Model):
    class Category(models.TextChoices):
        ORGANIC = "organic", "Organic"
        INORGANIC = "inorganic", "Inorganic"
        BIOFERTILIZER = "biofertilizer", "Biofertilizer"
        MICRONUTRIENT = "micronutrient", "Micronutrient"
        OTHER = "other", "Other"

    class QuantityUnit(models.TextChoices):
        KILOGRAM = "kg", "Kilograms"
        GRAM = "g", "Grams"
        LITRE = "l", "Litres"
        MILLILITRE = "ml", "Millilitres"
        BAG = "bag", "Bags"
        OTHER = "other", "Other"

    class ApplicationMethod(models.TextChoices):
        BROADCAST = "broadcast", "Broadcast"
        RING = "ring", "Ring application"
        FERTIGATION = "fertigation", "Fertigation"
        FOLIAR = "foliar", "Foliar spray"
        SOIL_DRENCH = "soil_drench", "Soil drench"
        OTHER = "other", "Other"

    plot = models.ForeignKey(
        Plot,
        on_delete=models.PROTECT,
        related_name="fertilizer_applications",
    )
    fertilizer_name = models.CharField(max_length=120)
    category = models.CharField(max_length=20, choices=Category.choices)
    quantity = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    quantity_unit = models.CharField(max_length=10, choices=QuantityUnit.choices)
    application_date = models.DateField()
    application_method = models.CharField(
        max_length=20,
        choices=ApplicationMethod.choices,
    )
    applied_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="fertilizer_applications_recorded",
    )
    cost = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    remarks = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-application_date", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=Decimal("0")),
                name="fertilizer_quantity_positive",
            ),
            models.CheckConstraint(
                condition=Q(cost__isnull=True) | Q(cost__gte=Decimal("0")),
                name="fertilizer_cost_nonnegative",
            ),
        ]

    def __str__(self):
        return f"{self.application_code} - {self.fertilizer_name}"

    @property
    def application_code(self):
        if self.pk is None:
            return "Not assigned"
        return f"FERT-{self.pk:06d}"

    def clean(self):
        super().clean()
        errors = {}
        if self.application_date and self.application_date > timezone.localdate():
            errors["application_date"] = (
                "Fertilizer application date cannot be in the future."
            )
        if self.plot_id and not self.plot.is_active:
            same_existing_plot = (
                self.pk
                and type(self).objects.filter(
                    pk=self.pk,
                    plot_id=self.plot_id,
                ).exists()
            )
            if not same_existing_plot:
                errors["plot"] = "New applications require an active plot."
        if errors:
            raise ValidationError(errors)


class MaintenanceActivity(models.Model):
    class ActivityType(models.TextChoices):
        WEEDING = "weeding", "Weeding"
        PRUNING = "pruning", "Pruning"
        IRRIGATION = "irrigation", "Irrigation"
        PLANT_CLEANING = "plant_cleaning", "Plant cleaning"
        SOIL_PREPARATION = "soil_preparation", "Soil preparation"
        DRAINAGE = "drainage", "Drainage maintenance"
        GENERAL = "general", "General maintenance"
        OTHER = "other", "Other"

    plot = models.ForeignKey(
        Plot,
        on_delete=models.PROTECT,
        related_name="maintenance_activities",
    )
    activity_type = models.CharField(max_length=24, choices=ActivityType.choices)
    activity_date = models.DateField()
    description = models.TextField()
    workers = models.ManyToManyField(
        Worker,
        blank=True,
        related_name="maintenance_activities",
    )
    related_task = models.ForeignKey(
        "tasks.WorkTask",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="maintenance_activities",
    )
    cost = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    remarks = models.TextField(blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="maintenance_activities_recorded",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-activity_date", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=Q(cost__isnull=True) | Q(cost__gte=Decimal("0")),
                name="maintenance_cost_nonnegative",
            )
        ]

    def __str__(self):
        return f"{self.activity_code} - {self.get_activity_type_display()}"

    @property
    def activity_code(self):
        if self.pk is None:
            return "Not assigned"
        return f"ACT-{self.pk:06d}"

    def clean(self):
        super().clean()
        errors = {}
        if self.activity_date and self.activity_date > timezone.localdate():
            errors["activity_date"] = "Activity date cannot be in the future."
        if self.plot_id and not self.plot.is_active:
            same_existing_plot = (
                self.pk
                and type(self).objects.filter(
                    pk=self.pk,
                    plot_id=self.plot_id,
                ).exists()
            )
            if not same_existing_plot:
                errors["plot"] = "New activities require an active plot."
        if (
            self.related_task_id
            and self.related_task.plot_id != self.plot_id
        ):
            errors["related_task"] = (
                "The related task must belong to the selected plot."
            )
        if errors:
            raise ValidationError(errors)
