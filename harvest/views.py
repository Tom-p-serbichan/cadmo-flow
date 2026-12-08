from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.models import User
from drying.models import DryingRecord
from plantation.access import visible_plots_for

from .access import visible_harvests_for
from .forms import HarvestAnalyticsForm, HarvestFilterForm, HarvestRecordForm
from .models import HarvestRecord


def _access_denied(request):
    return render(request, "errors/403.html", status=403)


def _can_manage_harvests(user):
    return user.role in (User.Role.FARMER, User.Role.SUPERVISOR)


def _quantity_totals(records):
    totals = records.values("quantity_unit").annotate(
        total=Sum("quantity")
    ).order_by("quantity_unit")
    unit_labels = dict(HarvestRecord.QuantityUnit.choices)
    return [
        {
            "unit": row["quantity_unit"],
            "unit_label": unit_labels[row["quantity_unit"]],
            "total": row["total"],
        }
        for row in totals
    ]


def _unit_display(unit):
    unit_label = dict(HarvestRecord.QuantityUnit.choices)[unit]
    return f"{unit_label} ({unit})"


def _chart_datasets(rows, labels, label_key):
    totals = {
        (row[label_key], row["quantity_unit"]): float(row["total"])
        for row in rows
    }
    units = sorted({row["quantity_unit"] for row in rows})
    return [
        {
            "label": _unit_display(unit),
            "unit_label": _unit_display(unit),
            "data": [
                totals.get((label, unit), 0)
                for label in labels["keys"]
            ],
        }
        for unit in units
    ]


def _analytics_context(records, form, comparison_records):
    daily_rows = list(
        records.values("harvest_date", "quantity_unit")
        .annotate(total=Sum("quantity"))
        .order_by("harvest_date", "quantity_unit")
    )
    daily_keys = sorted({row["harvest_date"] for row in daily_rows})
    daily_labels = {
        "keys": daily_keys,
        "display": [day.isoformat() for day in daily_keys],
    }
    daily_data = _chart_datasets(daily_rows, daily_labels, "harvest_date")

    monthly_rows = list(
        records.values("harvest_date__year", "harvest_date__month", "quantity_unit")
        .annotate(total=Sum("quantity"))
        .order_by("harvest_date__year", "harvest_date__month", "quantity_unit")
    )
    monthly_keys = sorted(
        {
            (row["harvest_date__year"], row["harvest_date__month"])
            for row in monthly_rows
        }
    )
    month_names = (
        "",
        "Jan",
        "Feb",
        "Mar",
        "Apr",
        "May",
        "Jun",
        "Jul",
        "Aug",
        "Sep",
        "Oct",
        "Nov",
        "Dec",
    )
    monthly_labels = {
        "keys": monthly_keys,
        "display": [
            f"{month_names[month]} {year}"
            for year, month in monthly_keys
        ],
    }
    for row in monthly_rows:
        row["month_key"] = (
            row["harvest_date__year"],
            row["harvest_date__month"],
        )
    monthly_data = _chart_datasets(monthly_rows, monthly_labels, "month_key")

    plot_rows = list(
        records.values("plot_id", "plot__name", "quantity_unit")
        .annotate(total=Sum("quantity"))
        .order_by("plot__name", "plot_id", "quantity_unit")
    )
    plot_keys = sorted(
        {(row["plot_id"], row["plot__name"]) for row in plot_rows},
        key=lambda item: (item[1].casefold(), item[0]),
    )
    plot_labels = {
        "keys": plot_keys,
        "display": [
            f"PLT-{plot_id:06d} · {name}"
            for plot_id, name in plot_keys
        ],
    }
    for row in plot_rows:
        row["plot_key"] = (row["plot_id"], row["plot__name"])
    plot_data = _chart_datasets(plot_rows, plot_labels, "plot_key")

    comparison_data = {"labels": [], "datasets": []}
    cleaned = form.cleaned_data if form.is_valid() else {}
    compare_from = cleaned.get("compare_from")
    compare_to = cleaned.get("compare_to")
    if compare_from and compare_to:
        report_from = cleaned.get("date_from")
        report_to = cleaned.get("date_to")
        comparison_ranges = [(report_from, report_to), (compare_from, compare_to)]
        if all(start and end for start, end in comparison_ranges):
            comparison_labels = [
                f"{start.isoformat()} – {end.isoformat()}"
                for start, end in comparison_ranges
            ]
            period_totals = []
            for start, end in comparison_ranges:
                period_totals.append(
                    dict(
                        comparison_records.filter(
                            harvest_date__gte=start,
                            harvest_date__lte=end,
                        )
                        .values("quantity_unit")
                        .annotate(total=Sum("quantity"))
                        .values_list("quantity_unit", "total")
                    )
                )
            units = sorted(set(period_totals[0]) | set(period_totals[1]))
            comparison_data = {
                "labels": comparison_labels,
                "datasets": [
                    {
                        "label": _unit_display(unit),
                        "unit_label": _unit_display(unit),
                        "data": [
                            float(period.get(unit, 0))
                            for period in period_totals
                        ],
                    }
                    for unit in units
                ],
            }

    return {
        "daily_chart": {"labels": daily_labels["display"], "datasets": daily_data},
        "monthly_chart": {
            "labels": monthly_labels["display"],
            "datasets": monthly_data,
        },
        "plot_chart": {"labels": plot_labels["display"], "datasets": plot_data},
        "comparison_chart": comparison_data,
    }


@login_required
def harvest_dashboard(request):
    if not _can_manage_harvests(request.user):
        return _access_denied(request)

    records = visible_harvests_for(request.user)
    form = HarvestAnalyticsForm(request.GET)
    filters_valid = form.is_valid()
    cleaned = form.cleaned_data if filters_valid else {}
    chart_records = records
    if not filters_valid:
        chart_records = chart_records.none()
    elif cleaned.get("date_from"):
        chart_records = chart_records.filter(
            harvest_date__gte=cleaned["date_from"]
        )
    if filters_valid and cleaned.get("date_to"):
        chart_records = chart_records.filter(
            harvest_date__lte=cleaned["date_to"]
        )

    today = timezone.localdate()
    today_records = records.filter(harvest_date=today)
    month_records = records.filter(
        harvest_date__year=today.year,
        harvest_date__month=today.month,
    )
    context = {
        "all_time_totals": _quantity_totals(records),
        "today_totals": _quantity_totals(today_records),
        "month_totals": _quantity_totals(month_records),
        "record_count": records.count(),
        "plot_count": records.values("plot_id").distinct().count(),
        "form": form,
        "can_create": True,
    }
    context.update(_analytics_context(chart_records, form, records))
    return render(request, "harvest/dashboard.html", context)


@login_required
def harvest_list(request):
    if not _can_manage_harvests(request.user):
        return _access_denied(request)

    filters = HarvestFilterForm(request.GET, user=request.user)
    records = visible_harvests_for(request.user)
    if filters.is_valid():
        cleaned = filters.cleaned_data
        search = cleaned["search"].strip()
        if search:
            search_query = (
                Q(plot__name__icontains=search)
                | Q(quality_grade__icontains=search)
                | Q(remarks__icontains=search)
                | Q(recorded_by__username__icontains=search)
                | Q(recorded_by__first_name__icontains=search)
                | Q(recorded_by__last_name__icontains=search)
                | Q(supervisor__username__icontains=search)
                | Q(workers__user__first_name__icontains=search)
                | Q(workers__user__last_name__icontains=search)
            )
            harvest_number = search.upper()
            if harvest_number.startswith("HRV-"):
                harvest_number = harvest_number[4:]
            if harvest_number.isdigit():
                search_query |= Q(pk=int(harvest_number))
            records = records.filter(search_query)
        if cleaned["date_from"]:
            records = records.filter(harvest_date__gte=cleaned["date_from"])
        if cleaned["date_to"]:
            records = records.filter(harvest_date__lte=cleaned["date_to"])
        if cleaned["plot"]:
            records = records.filter(plot=cleaned["plot"])
        if cleaned["month"]:
            records = records.filter(harvest_date__month=cleaned["month"])
        if cleaned["year"]:
            records = records.filter(harvest_date__year=cleaned["year"])
    elif request.GET:
        records = records.none()

    page_obj = Paginator(records.distinct(), 20).get_page(
        request.GET.get("page")
    )
    for record in page_obj.object_list:
        record.can_edit_harvest = (
            request.user.role == User.Role.FARMER
            or record.recorded_by_id == request.user.pk
        )
    return render(
        request,
        "harvest/list.html",
        {
            "filters": filters,
            "page_obj": page_obj,
            "can_create": True,
            "can_delete": request.user.role == User.Role.FARMER,
        },
    )


@login_required
def harvest_create(request):
    if not _can_manage_harvests(request.user):
        return _access_denied(request)

    if request.method == "POST":
        form = HarvestRecordForm(request.POST, user=request.user)
        if form.is_valid():
            with transaction.atomic():
                record = form.save(commit=False)
                record.recorded_by = request.user
                if request.user.role == User.Role.SUPERVISOR:
                    record.supervisor = request.user
                record.full_clean()
                record.save()
                form.save_m2m()
            messages.success(request, f"{record.harvest_code} was recorded.")
            return redirect("harvest:detail", pk=record.pk)
    else:
        initial = {}
        raw_plot_id = request.GET.get("plot")
        try:
            plot_id = int(raw_plot_id)
        except (TypeError, ValueError):
            plot_id = None
        if plot_id and visible_plots_for(request.user).filter(
            pk=plot_id,
            is_active=True,
        ).exists():
            initial["plot"] = plot_id
        if request.user.role == User.Role.SUPERVISOR:
            initial["supervisor"] = request.user
        form = HarvestRecordForm(user=request.user, initial=initial)

    return render(
        request,
        "harvest/form.html",
        {"form": form, "is_create": True},
    )


@login_required
def harvest_detail(request, pk):
    if not _can_manage_harvests(request.user):
        return _access_denied(request)
    record = get_object_or_404(visible_harvests_for(request.user), pk=pk)
    can_edit = (
        request.user.role == User.Role.FARMER
        or record.recorded_by_id == request.user.pk
    )
    return render(
        request,
        "harvest/detail.html",
        {
            "record": record,
            "can_edit": can_edit,
            "can_delete": request.user.role == User.Role.FARMER,
        },
    )


@login_required
def harvest_update(request, pk):
    if not _can_manage_harvests(request.user):
        return _access_denied(request)
    records = visible_harvests_for(request.user)
    if request.user.role == User.Role.SUPERVISOR:
        records = records.filter(recorded_by=request.user)
    record = get_object_or_404(records, pk=pk)

    if request.method == "POST":
        form = HarvestRecordForm(
            request.POST,
            instance=record,
            user=request.user,
        )
        if form.is_valid():
            with transaction.atomic():
                record = form.save(commit=False)
                if request.user.role == User.Role.SUPERVISOR:
                    record.supervisor = request.user
                record.full_clean()
                record.save()
                form.save_m2m()
            messages.success(request, f"{record.harvest_code} was updated.")
            return redirect("harvest:detail", pk=record.pk)
    else:
        form = HarvestRecordForm(instance=record, user=request.user)

    return render(
        request,
        "harvest/form.html",
        {"form": form, "is_create": False, "record": record},
    )


@login_required
def harvest_delete(request, pk):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)
    record = get_object_or_404(HarvestRecord, pk=pk)
    if request.method == "POST":
        if request.POST.get("confirm") != "yes":
            messages.error(request, "Confirm the deletion to continue.")
            return redirect("harvest:detail", pk=record.pk)
        if DryingRecord.objects.filter(harvest_record=record).exists():
            messages.error(
                request,
                "This harvest has a linked drying batch and cannot be deleted.",
            )
            return redirect("harvest:detail", pk=record.pk)
        harvest_code = record.harvest_code
        record.delete()
        messages.success(request, f"{harvest_code} was deleted.")
        return redirect("harvest:list")
    if request.method != "GET":
        return _access_denied(request)
    return render(
        request,
        "harvest/confirm_delete.html",
        {"record": record},
    )
