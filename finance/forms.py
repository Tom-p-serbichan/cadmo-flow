from datetime import datetime
from decimal import Decimal

from django import forms
from django.db.models import Q
from django.utils import timezone

from drying.models import DryingRecord, DryingStatus
from drying.quantities import grams_in_dried_unit
from plantation.access import visible_plots_for
from plantation.models import Plot

from .models import (
    CardamomSale,
    ManualExpense,
    Payment,
    SalaryStatement,
)
from .validators import validate_receipt_signature


class SalaryMonthForm(forms.Form):
    month = forms.CharField(
        widget=forms.DateInput(attrs={"type": "month", "class": "form-control"}),
        initial=timezone.localdate().strftime("%Y-%m"),
    )

    def clean_month(self):
        value = self.cleaned_data["month"]
        try:
            return datetime.strptime(value, "%Y-%m").date().replace(day=1)
        except ValueError as exc:
            raise forms.ValidationError("Select a valid salary month.") from exc


class SalaryAdjustmentForm(forms.Form):
    worker_id = forms.IntegerField(widget=forms.HiddenInput)
    additional_payments = forms.DecimalField(
        required=False,
        initial=Decimal("0.00"),
        min_value=Decimal("0.00"),
        max_digits=11,
        decimal_places=2,
        widget=forms.NumberInput(
            attrs={"class": "form-control", "min": "0", "step": "0.01"}
        ),
    )
    deductions = forms.DecimalField(
        required=False,
        initial=Decimal("0.00"),
        min_value=Decimal("0.00"),
        max_digits=11,
        decimal_places=2,
        widget=forms.NumberInput(
            attrs={"class": "form-control", "min": "0", "step": "0.01"}
        ),
    )
    advances = forms.DecimalField(
        required=False,
        initial=Decimal("0.00"),
        min_value=Decimal("0.00"),
        max_digits=11,
        decimal_places=2,
        widget=forms.NumberInput(
            attrs={"class": "form-control", "min": "0", "step": "0.01"}
        ),
    )


class PaymentForm(forms.ModelForm):
    class Meta:
        model = Payment
        fields = ("amount", "payment_date", "method", "reference")
        widgets = {
            "amount": forms.NumberInput(
                attrs={"class": "form-control", "min": "0.01", "step": "0.01"}
            ),
            "payment_date": forms.DateInput(
                attrs={"type": "date", "class": "form-control"}
            ),
            "method": forms.Select(attrs={"class": "form-select"}),
            "reference": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "maxlength": "255",
                    "placeholder": "Optional transaction reference or remarks",
                }
            ),
        }

class CardamomSaleForm(forms.ModelForm):
    class Meta:
        model = CardamomSale
        fields = (
            "drying_record",
            "sale_date",
            "buyer_name",
            "buyer_contact",
            "quantity_sold",
            "quantity_unit",
            "price_per_kg",
            "amount_received",
            "payment_method",
            "reference",
            "remarks",
        )
        widgets = {
            "drying_record": forms.Select(attrs={"class": "form-select"}),
            "sale_date": forms.DateInput(
                attrs={"type": "date", "class": "form-control"}
            ),
            "buyer_name": forms.TextInput(
                attrs={"class": "form-control", "maxlength": "150"}
            ),
            "buyer_contact": forms.TextInput(
                attrs={"class": "form-control", "maxlength": "30"}
            ),
            "quantity_sold": forms.NumberInput(
                attrs={"class": "form-control", "min": "0.001", "step": "0.001"}
            ),
            "quantity_unit": forms.Select(attrs={"class": "form-select"}),
            "price_per_kg": forms.NumberInput(
                attrs={"class": "form-control", "min": "0.01", "step": "0.01"}
            ),
            "amount_received": forms.NumberInput(
                attrs={"class": "form-control", "min": "0", "step": "0.01"}
            ),
            "payment_method": forms.Select(attrs={"class": "form-select"}),
            "reference": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "maxlength": "255",
                    "placeholder": "Optional reference or remarks",
                }
            ),
            "remarks": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
        }

    def __init__(self, *args, instance=None, **kwargs):
        super().__init__(*args, instance=instance, **kwargs)
        records = DryingRecord.objects.filter(
            status=DryingStatus.COMPLETED
        ).select_related("harvest_record__plot")
        if instance and instance.pk:
            records = records.filter(pk=instance.drying_record_id)
            self.fields["drying_record"].disabled = True
        else:
            records = records.order_by("-completed_at", "-pk")
        self.fields["drying_record"].queryset = records
        previously_reserved = (
            instance.quantity_sold_grams
            if instance and instance.pk
            else Decimal("0")
        )
        self.drying_details = {
            str(record.pk): {
                "drying_code": record.drying_code,
                "harvest_code": record.harvest_record.harvest_code,
                "plot": record.harvest_record.plot.name,
                "available_quantity": str(
                    grams_in_dried_unit(
                        record.available_quantity_grams
                        + (
                            previously_reserved
                            if instance
                            and record.pk == instance.drying_record_id
                            else Decimal("0")
                        ),
                        record.dried_quantity_unit,
                    )
                ),
                "available_unit": record.dried_quantity_unit,
            }
            for record in records
        }

        def drying_record_label(record):
            available = record.available_quantity_grams
            if instance and record.pk == instance.drying_record_id:
                available += previously_reserved
            available_kg = grams_in_dried_unit(available, "kg")
            return (
                f"{record.drying_code} · {record.harvest_record.plot.name} · "
                f"{available_kg:.3f} kg available"
            )

        self.fields["drying_record"].label_from_instance = drying_record_label


class CardamomSaleFilterForm(forms.Form):
    search = forms.CharField(
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Search buyer, sale ID, plot or harvest",
            }
        ),
    )
    date_from = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )
    date_to = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )
    plot = forms.ModelChoiceField(
        queryset=Plot.objects.none(),
        required=False,
        empty_label="All plots",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    payment_status = forms.ChoiceField(
        required=False,
        choices=(
            ("", "All payment statuses"),
            ("unpaid", "Unpaid"),
            ("partial", "Partially paid"),
            ("paid", "Paid"),
        ),
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["plot"].queryset = visible_plots_for(user).order_by("name")

    def clean(self):
        cleaned_data = super().clean()
        date_from = cleaned_data.get("date_from")
        date_to = cleaned_data.get("date_to")
        if date_from and date_to and date_to < date_from:
            self.add_error("date_to", "End date cannot be before start date.")
        return cleaned_data


class ManualExpenseForm(forms.ModelForm):
    class Meta:
        model = ManualExpense
        fields = (
            "expense_date",
            "category",
            "title",
            "description",
            "amount",
            "amount_paid",
            "payment_method",
            "vendor_name",
            "plot",
            "receipt",
            "remarks",
        )
        widgets = {
            "expense_date": forms.DateInput(attrs={"type": "date"}),
            "description": forms.Textarea(attrs={"rows": 3}),
            "amount": forms.NumberInput(attrs={"min": "0.01", "step": "0.01"}),
            "amount_paid": forms.NumberInput(attrs={"min": "0", "step": "0.01"}),
            "vendor_name": forms.TextInput(attrs={"maxlength": "150"}),
            "remarks": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        plots = Plot.objects.all()
        if self.instance and self.instance.pk:
            plots = plots.filter(
                Q(is_active=True)
                | Q(pk=self.instance.plot_id)
            )
        else:
            plots = plots.filter(is_active=True)
        self.fields["plot"].queryset = plots.order_by("name")
        for field in self.fields.values():
            widget_class = (
                "form-select"
                if isinstance(field.widget, forms.Select)
                else "form-control"
            )
            field.widget.attrs["class"] = widget_class

    def clean_receipt(self):
        receipt = self.files.get("receipt")
        if receipt:
            validate_receipt_signature(receipt)
            return receipt
        return self.cleaned_data.get("receipt")


class ManualExpenseFilterForm(forms.Form):
    search = forms.CharField(
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Search title or supplier",
            }
        ),
    )
    date_from = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )
    date_to = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )
    category = forms.ChoiceField(
        required=False,
        choices=(("", "All categories"), *ManualExpense.Category.choices),
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    payment_status = forms.ChoiceField(
        required=False,
        choices=(
            ("", "All payment statuses"),
            ("unpaid", "Unpaid"),
            ("partial", "Partially Paid"),
            ("paid", "Fully Paid"),
        ),
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    plot = forms.ModelChoiceField(
        queryset=Plot.objects.none(),
        required=False,
        empty_label="All plots",
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["plot"].queryset = Plot.objects.order_by("name")

    def clean(self):
        cleaned_data = super().clean()
        date_from = cleaned_data.get("date_from")
        date_to = cleaned_data.get("date_to")
        if date_from and date_to and date_to < date_from:
            self.add_error("date_to", "End date cannot be before start date.")
        return cleaned_data


class FinancialRangeForm(forms.Form):
    PERIOD_CHOICES = (
        ("this_month", "This Month"),
        ("last_month", "Last Month"),
        ("last_3_months", "Last 3 Months"),
        ("this_year", "This Year"),
        ("custom", "Custom Date Range"),
    )

    period = forms.ChoiceField(
        choices=PERIOD_CHOICES,
        initial="this_month",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    date_from = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )
    date_to = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("period") == "custom":
            date_from = cleaned_data.get("date_from")
            date_to = cleaned_data.get("date_to")
            if not date_from:
                self.add_error("date_from", "Choose a start date.")
            if not date_to:
                self.add_error("date_to", "Choose an end date.")
            if date_from and date_to and date_to < date_from:
                self.add_error("date_to", "End date cannot be before start date.")
        return cleaned_data


class TransactionFilterForm(forms.Form):
    date_from = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )
    date_to = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )
    transaction_type = forms.ChoiceField(
        required=False,
        choices=(
            ("", "All transactions"),
            ("sale", "Cardamom sales"),
            ("expense", "Manual expenses"),
            ("salary", "Worker salary payments"),
        ),
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    def clean(self):
        cleaned_data = super().clean()
        date_from = cleaned_data.get("date_from")
        date_to = cleaned_data.get("date_to")
        if date_from and date_to and date_to < date_from:
            self.add_error("date_to", "End date cannot be before start date.")
        return cleaned_data
