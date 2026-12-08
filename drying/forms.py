from decimal import Decimal

from django import forms
from django.db.models import Q

from harvest.models import HarvestRecord
from plantation.access import visible_plots_for
from plantation.models import Plot

from .access import eligible_harvests_for
from .models import DriedQuantityUnit, DryingRecord, DryingStatus
from .quantities import harvest_quantity_in_grams


class DryingRecordForm(forms.ModelForm):
    started_at = forms.DateTimeField(
        required=False,
        input_formats=("%Y-%m-%dT%H:%M",),
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={"type": "datetime-local"},
        ),
    )
    completed_at = forms.DateTimeField(
        required=False,
        input_formats=("%Y-%m-%dT%H:%M",),
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={"type": "datetime-local"},
        ),
    )

    class Meta:
        model = DryingRecord
        fields = (
            "harvest_record",
            "drying_method",
            "machine_identifier",
            "started_at",
            "completed_at",
            "dried_quantity",
            "dried_quantity_unit",
            "status",
            "remarks",
        )
        widgets = {
            "machine_identifier": forms.TextInput(
                attrs={"maxlength": 100, "placeholder": "Optional machine name or ID"}
            ),
            "dried_quantity": forms.NumberInput(
                attrs={"min": "0.001", "step": "0.001"}
            ),
            "remarks": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        eligible = eligible_harvests_for(user)
        current_harvest_id = (
            self.instance.harvest_record_id if self.instance.pk else None
        )
        harvest_scope = Q(drying_record__isnull=True)
        if current_harvest_id:
            harvest_scope |= Q(pk=current_harvest_id)
            self.fields["harvest_record"].disabled = True
        self.fields["harvest_record"].queryset = eligible.filter(
            harvest_scope
        ).order_by("-harvest_date", "-pk")
        harvests = list(self.fields["harvest_record"].queryset)
        self.harvest_details = {
            str(harvest.pk): {
                "harvest_code": harvest.harvest_code,
                "date": harvest.harvest_date.strftime("%d %b %Y"),
                "plot": f"{harvest.plot.plot_code} · {harvest.plot.name}",
                "quantity": str(harvest.quantity),
                "unit": harvest.quantity_unit,
            }
            for harvest in harvests
        }
        self.fields["harvest_record"].label_from_instance = (
            lambda harvest: (
                f"{harvest.harvest_code} · {harvest.plot.name} · "
                f"{harvest.quantity} {harvest.quantity_unit}"
            )
        )
        self.fields["drying_method"].disabled = True
        self.fields["dried_quantity_unit"].required = False
        if not self.instance.pk:
            self.fields["drying_method"].initial = DryingRecord.Method.MACHINE
            self.fields["dried_quantity_unit"].initial = (
                DriedQuantityUnit.KILOGRAM
            )
        _style_fields(self)

    def clean(self):
        cleaned_data = super().clean()
        if not cleaned_data.get("dried_quantity_unit"):
            cleaned_data["dried_quantity_unit"] = DriedQuantityUnit.KILOGRAM
        harvest = cleaned_data.get("harvest_record")
        if harvest and not self.instance.pk:
            if harvest.quantity_unit == HarvestRecord.QuantityUnit.BAG:
                self.add_error(
                    "harvest_record",
                    "This harvest is measured in bags without a weight conversion. "
                    "Record its weight in grams, kilograms, or tonnes first.",
                )
            else:
                self.instance.fresh_quantity = harvest.quantity
                self.instance.fresh_quantity_unit = harvest.quantity_unit
                try:
                    harvest_quantity_in_grams(
                        harvest.quantity,
                        harvest.quantity_unit,
                    )
                except ValueError:
                    self.add_error(
                        "harvest_record",
                        "The harvest unit cannot be converted to a drying weight.",
                    )
        return cleaned_data


class DryingHistoryFilterForm(forms.Form):
    search = forms.CharField(
        required=False,
        widget=forms.TextInput(
            attrs={
                "placeholder": "Search harvest, plot, or machine",
            }
        ),
    )
    date_from = forms.DateField(
        required=False,
        label="Harvest date from",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    date_to = forms.DateField(
        required=False,
        label="Harvest date to",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    plot = forms.ModelChoiceField(
        queryset=Plot.objects.none(),
        required=False,
        empty_label="All authorized plots",
    )
    status = forms.ChoiceField(
        required=False,
        choices=[("", "All statuses"), *DryingStatus.choices],
    )
    yield_min = forms.DecimalField(
        required=False,
        label="Minimum yield (%)",
        min_value=Decimal("0"),
        max_value=Decimal("100"),
        max_digits=5,
        decimal_places=2,
    )
    yield_max = forms.DecimalField(
        required=False,
        label="Maximum yield (%)",
        min_value=Decimal("0"),
        max_value=Decimal("100"),
        max_digits=5,
        decimal_places=2,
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
        yield_min = cleaned_data.get("yield_min")
        yield_max = cleaned_data.get("yield_max")
        if yield_min is not None and yield_max is not None and yield_min > yield_max:
            self.add_error(
                "yield_max",
                "Maximum yield cannot be lower than minimum yield.",
            )
        return cleaned_data


class DryingAnalyticsFilterForm(forms.Form):
    date_from = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    date_to = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style_fields(self)

    def clean(self):
        cleaned_data = super().clean()
        date_from = cleaned_data.get("date_from")
        date_to = cleaned_data.get("date_to")
        if date_from and date_to and date_to < date_from:
            self.add_error("date_to", "End date cannot be before start date.")
        return cleaned_data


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
