from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MinValueValidator
from django.db import models
from django.db.models import Q, Sum
from django.utils import timezone

from drying.models import DryingRecord, DryingStatus, DriedQuantityUnit
from drying.quantities import grams_in_dried_unit, sale_quantity_in_grams
from plantation.models import Plot
from workers.models import Worker

from .validators import (
    ALLOWED_RECEIPT_EXTENSIONS,
    receipt_upload_path,
    validate_receipt_size,
)


MONEY_ZERO = Decimal("0.00")
MONEY_QUANTUM = Decimal("0.01")


def money(value):
    return value.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)


class SalaryStatement(models.Model):
    class PaymentStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        PARTIAL = "partial", "Partially paid"
        PAID = "paid", "Paid"
        NO_PAYABLE = "no_payable", "No payable amount"

    worker = models.ForeignKey(
        Worker,
        on_delete=models.PROTECT,
        related_name="salary_statements",
    )
    salary_month = models.DateField()
    daily_wage = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(MONEY_ZERO)],
    )
    present_days = models.PositiveIntegerField(default=0)
    half_days = models.PositiveIntegerField(default=0)
    absent_days = models.PositiveIntegerField(default=0)
    additional_payments = models.DecimalField(
        max_digits=11,
        decimal_places=2,
        default=MONEY_ZERO,
        validators=[MinValueValidator(MONEY_ZERO)],
    )
    deductions = models.DecimalField(
        max_digits=11,
        decimal_places=2,
        default=MONEY_ZERO,
        validators=[MinValueValidator(MONEY_ZERO)],
    )
    advances = models.DecimalField(
        max_digits=11,
        decimal_places=2,
        default=MONEY_ZERO,
        validators=[MinValueValidator(MONEY_ZERO)],
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="salary_statements_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-salary_month", "worker__user__first_name", "worker__user__last_name"]
        constraints = [
            models.UniqueConstraint(
                fields=("worker", "salary_month"),
                name="unique_worker_salary_per_month",
            ),
            models.CheckConstraint(
                condition=(
                    Q(daily_wage__gte=MONEY_ZERO)
                    & Q(additional_payments__gte=MONEY_ZERO)
                    & Q(deductions__gte=MONEY_ZERO)
                    & Q(advances__gte=MONEY_ZERO)
                ),
                name="salary_amounts_nonnegative",
            ),
        ]

    def __str__(self):
        return f"{self.worker} - {self.salary_month:%B %Y}"

    def clean(self):
        super().clean()
        errors = {}
        if self.salary_month and self.salary_month.day != 1:
            errors["salary_month"] = "Salary month must be the first day of a month."
        if self.payable_amount < MONEY_ZERO:
            errors["advances"] = "Deductions and advances cannot exceed earned wages and additional payments."
        if errors:
            raise ValidationError(errors)

    @property
    def earned_wage(self):
        full_day_wages = self.daily_wage * self.present_days
        half_day_wages = self.daily_wage * self.half_days * Decimal("0.5")
        return money(full_day_wages + half_day_wages)

    @property
    def payable_amount(self):
        return money(
            self.earned_wage
            + self.additional_payments
            - self.deductions
            - self.advances
        )

    @property
    def total_working_days(self):
        return Decimal(self.present_days) + (
            Decimal(self.half_days) * Decimal("0.5")
        )

    @property
    def amount_paid(self):
        if "payments" in getattr(self, "_prefetched_objects_cache", {}):
            return sum(
                (payment.amount for payment in self.payments.all()),
                MONEY_ZERO,
            )
        total = self.payments.aggregate(total=Sum("amount"))["total"]
        return total if total is not None else MONEY_ZERO

    @property
    def remaining_balance(self):
        return money(self.payable_amount - self.amount_paid)

    @property
    def payment_status(self):
        if self.payable_amount <= MONEY_ZERO:
            return self.PaymentStatus.NO_PAYABLE
        if self.remaining_balance <= MONEY_ZERO:
            return self.PaymentStatus.PAID
        if self.amount_paid > MONEY_ZERO:
            return self.PaymentStatus.PARTIAL
        return self.PaymentStatus.PENDING

    @property
    def payment_status_label(self):
        return self.PaymentStatus(self.payment_status).label


class Payment(models.Model):
    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        BANK_TRANSFER = "bank_transfer", "Bank Transfer"
        UPI = "upi", "UPI"

    salary_statement = models.ForeignKey(
        SalaryStatement,
        on_delete=models.PROTECT,
        related_name="payments",
    )
    amount = models.DecimalField(
        max_digits=11,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    payment_date = models.DateField()
    method = models.CharField(max_length=20, choices=Method.choices)
    reference = models.CharField(max_length=255, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="salary_payments_recorded",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-payment_date", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=Decimal("0")),
                name="salary_payment_amount_positive",
            )
        ]

    def __str__(self):
        return f"{self.salary_statement} - {self.amount} ({self.get_method_display()})"


class CardamomSale(models.Model):
    class PaymentMethod(models.TextChoices):
        CASH = "cash", "Cash"
        UPI = "upi", "UPI"
        BANK_TRANSFER = "bank_transfer", "Bank Transfer"
        OTHER = "other", "Other"

    drying_record = models.ForeignKey(
        DryingRecord,
        on_delete=models.PROTECT,
        related_name="sales",
    )
    sale_date = models.DateField()
    buyer_name = models.CharField(max_length=150)
    buyer_contact = models.CharField(max_length=30, blank=True)
    quantity_sold = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    quantity_unit = models.CharField(
        max_length=2,
        choices=DriedQuantityUnit.choices,
    )
    price_per_kg = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    amount_received = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=MONEY_ZERO,
        validators=[MinValueValidator(MONEY_ZERO)],
    )
    payment_method = models.CharField(
        max_length=20,
        choices=PaymentMethod.choices,
        default=PaymentMethod.OTHER,
    )
    reference = models.CharField(max_length=255, blank=True)
    remarks = models.TextField(blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="cardamom_sales_recorded",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-sale_date", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity_sold__gt=Decimal("0")),
                name="cardamom_sale_quantity_positive",
            ),
            models.CheckConstraint(
                condition=Q(price_per_kg__gt=Decimal("0")),
                name="cardamom_sale_price_positive",
            ),
            models.CheckConstraint(
                condition=Q(amount_received__gte=MONEY_ZERO),
                name="cardamom_sale_received_nonnegative",
            ),
        ]

    def __str__(self):
        return f"{self.buyer_name} · {self.quantity_sold} {self.quantity_unit}"

    @property
    def sale_code(self):
        return f"SALE-{self.pk:06d}" if self.pk else "Not assigned"

    @property
    def quantity_sold_grams(self):
        return sale_quantity_in_grams(self.quantity_sold, self.quantity_unit)

    @property
    def total_amount(self):
        quantity_kg = self.quantity_sold_grams / Decimal("1000")
        return money(quantity_kg * self.price_per_kg)

    @property
    def balance_due(self):
        return money(self.total_amount - self.amount_received)

    @property
    def payment_status(self):
        if self.amount_received <= MONEY_ZERO:
            return "Unpaid"
        if self.balance_due <= MONEY_ZERO:
            return "Paid"
        return "Partially paid"

    @property
    def payment_status_key(self):
        if self.amount_received <= MONEY_ZERO:
            return "unpaid"
        if self.balance_due <= MONEY_ZERO:
            return "paid"
        return "partial"

    def clean(self):
        super().clean()
        errors = {}
        if self.drying_record_id:
            drying_record = self.drying_record
            if drying_record.status != DryingStatus.COMPLETED:
                errors["drying_record"] = (
                    "Sales can only use stock from completed drying batches."
                )
            elif self.quantity_sold and self.quantity_unit in DriedQuantityUnit.values:
                try:
                    quantity_grams = self.quantity_sold_grams
                    prior_sales = drying_record.sales.all()
                    if self.pk:
                        prior_sales = prior_sales.exclude(pk=self.pk)
                    already_sold = sum(
                        (
                            sale.quantity_sold_grams
                            for sale in prior_sales.only(
                                "quantity_sold",
                                "quantity_unit",
                            )
                        ),
                        Decimal("0"),
                    )
                    available_grams = drying_record.dried_quantity_grams - already_sold
                    if quantity_grams > available_grams:
                        errors["quantity_sold"] = (
                            "Sale quantity exceeds the available dried stock "
                            f"({grams_in_dried_unit(available_grams, self.quantity_unit)} "
                            f"{self.quantity_unit})."
                        )
                except ValueError:
                    errors["quantity_unit"] = "Select a supported sale unit."
        if (
            self.amount_received
            and self.quantity_sold
            and self.quantity_unit in DriedQuantityUnit.values
            and self.price_per_kg
            and self.amount_received > self.total_amount
        ):
            errors["amount_received"] = (
                "Amount received cannot exceed the total sale amount."
            )
        if self.sale_date and self.sale_date > timezone.localdate():
            errors["sale_date"] = "Sale date cannot be in the future."
        if errors:
            raise ValidationError(errors)


class ManualExpense(models.Model):
    class Category(models.TextChoices):
        FERTILIZER = "fertilizer", "Fertilizer"
        PESTICIDES = "pesticides", "Pesticides"
        SEEDS = "seeds", "Seeds and Planting"
        EQUIPMENT = "equipment", "Equipment"
        TRANSPORTATION = "transportation", "Transportation"
        IRRIGATION = "irrigation", "Irrigation"
        MAINTENANCE = "maintenance", "Maintenance"
        LABOUR = "labour", "Labour"
        UTILITIES = "utilities", "Electricity and Utilities"
        OTHER = "other", "Other"

    class PaymentMethod(models.TextChoices):
        CASH = "cash", "Cash"
        UPI = "upi", "UPI"
        BANK_TRANSFER = "bank_transfer", "Bank Transfer"
        OTHER = "other", "Other"

    expense_date = models.DateField()
    category = models.CharField(max_length=20, choices=Category.choices)
    title = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    amount_paid = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=MONEY_ZERO,
        validators=[MinValueValidator(MONEY_ZERO)],
    )
    payment_method = models.CharField(
        max_length=20,
        choices=PaymentMethod.choices,
        default=PaymentMethod.OTHER,
    )
    vendor_name = models.CharField(max_length=150, blank=True)
    plot = models.ForeignKey(
        Plot,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="manual_expenses",
    )
    receipt = models.FileField(
        upload_to=receipt_upload_path,
        blank=True,
        validators=[
            FileExtensionValidator(
                allowed_extensions=[
                    extension.removeprefix(".")
                    for extension in ALLOWED_RECEIPT_EXTENSIONS
                ]
            ),
            validate_receipt_size,
        ],
    )
    remarks = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="manual_expenses_created",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="manual_expenses_updated",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-expense_date", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=Decimal("0")),
                name="manual_expense_amount_positive",
            ),
            models.CheckConstraint(
                condition=(
                    Q(amount_paid__gte=MONEY_ZERO)
                    & Q(amount_paid__lte=models.F("amount"))
                ),
                name="manual_expense_paid_within_total",
            ),
        ]

    def __str__(self):
        return f"{self.expense_code} · {self.title}"

    @property
    def expense_code(self):
        return f"EXP-{self.pk:06d}" if self.pk else "Not assigned"

    @property
    def outstanding_amount(self):
        return money(self.amount - self.amount_paid)

    @property
    def payment_status(self):
        if self.amount_paid <= MONEY_ZERO:
            return "unpaid"
        if self.outstanding_amount <= MONEY_ZERO:
            return "paid"
        return "partial"

    @property
    def payment_status_label(self):
        return {
            "unpaid": "Unpaid",
            "partial": "Partially Paid",
            "paid": "Fully Paid",
        }[self.payment_status]

    def clean(self):
        super().clean()
        errors = {}
        if self.amount is not None and self.amount <= MONEY_ZERO:
            errors["amount"] = "Expense amount must be greater than zero."
        if self.amount_paid is not None and self.amount_paid < MONEY_ZERO:
            errors["amount_paid"] = "Amount paid cannot be negative."
        if (
            self.amount is not None
            and self.amount_paid is not None
            and self.amount_paid > self.amount
        ):
            errors["amount_paid"] = (
                "Amount paid cannot exceed the total expense amount."
            )
        if self.expense_date and self.expense_date > timezone.localdate():
            errors["expense_date"] = "Expense date cannot be in the future."
        if errors:
            raise ValidationError(errors)
