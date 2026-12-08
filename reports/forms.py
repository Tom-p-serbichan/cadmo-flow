from django import forms

from finance.forms import FinancialRangeForm


REPORT_CHOICES = (
    ("overview", "Overview"),
    ("harvest", "Harvest"),
    ("drying", "Drying"),
    ("workers", "Workers"),
    ("plantation", "Plantation"),
    ("stock_sales", "Stock & sales"),
    ("finance", "Financial"),
)


class ReportFilterForm(FinancialRangeForm):
    report = forms.ChoiceField(
        choices=REPORT_CHOICES,
        initial="overview",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
