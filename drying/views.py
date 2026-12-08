from collections import defaultdict
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.models import User

from .access import eligible_harvests_for, visible_drying_records_for
from .forms import (
    DryingAnalyticsFilterForm,
    DryingHistoryFilterForm,
    DryingRecordForm,
)
from .models import DryingRecord, DryingStatus
from .quantities import GRAMS_PER_KILOGRAM
from .services import lock_drying_stock


def _access_denied(request):
    return render(request, "errors/403.html", status=403)


def _can_manage(user):
    return user.role in (User.Role.FARMER, User.Role.SUPERVISOR)


def _can_edit(user, record):
    return (
        user.role == User.Role.FARMER
        or (
            user.role == User.Role.SUPERVISOR
            and record.recorded_by_id == user.pk
        )
    )


def _format_kg(quantity_grams):
    return (quantity_grams / GRAMS_PER_KILOGRAM).quantize(
        Decimal("0.001")
    )


def _chart_data(records):
    monthly = defaultdict(lambda: {"fresh": Decimal("0"), "dried": Decimal("0")})
    daily = defaultdict(lambda: {"loss": Decimal("0"), "fresh": Decimal("0"), "dried": Decimal("0")})
    for record in records:
        if record.status != DryingStatus.COMPLETED:
            continue
        month = record.completed_at.strftime("%Y-%m")
        day = record.completed_at.date().isoformat()
        fresh = record.fresh_quantity_grams
        dried = record.dried_quantity_grams
        monthly[month]["fresh"] += fresh
        monthly[month]["dried"] += dried
        daily[day]["fresh"] += fresh
        daily[day]["dried"] += dried
        daily[day]["loss"] += fresh - dried

    month_labels = sorted(monthly)
    daily_labels = sorted(daily)
    monthly_data = {
        "labels": month_labels,
        "datasets": [
            {
                "label": "Fresh input (kg)",
                "data": [float(_format_kg(monthly[key]["fresh"])) for key in month_labels],
            },
            {
                "label": "Dried output (kg)",
                "data": [float(_format_kg(monthly[key]["dried"])) for key in month_labels],
            },
        ],
    }
    daily_data = {
        "labels": daily_labels,
        "datasets": [
            {
                "label": "Weight loss (kg)",
                "data": [float(_format_kg(daily[key]["loss"])) for key in daily_labels],
            }
        ],
    }
    yield_data = {
        "labels": month_labels,
        "datasets": [
            {
                "label": "Dried yield (%)",
                "data": [
                    float(
                        (
                            monthly[key]["dried"]
                            / monthly[key]["fresh"]
                            * Decimal("100")
                        ).quantize(Decimal("0.01"))
                    )
                    for key in month_labels
                    if monthly[key]["fresh"] > Decimal("0")
                ],
            }
        ],
    }
    return monthly_data, daily_data, yield_data


@login_required
def drying_dashboard(request):
    if not _can_manage(request.user):
        return _access_denied(request)
    records = visible_drying_records_for(request.user)
    completed = [
        record for record in records
        if record.status == DryingStatus.COMPLETED
    ]
    form = DryingAnalyticsFilterForm(request.GET or None)
    valid = form.is_valid()
    chart_records = records
    if request.GET and not valid:
        chart_records = records.none()
    elif valid:
        if form.cleaned_data.get("date_from"):
            chart_records = chart_records.filter(
                completed_at__date__gte=form.cleaned_data["date_from"]
            )
        if form.cleaned_data.get("date_to"):
            chart_records = chart_records.filter(
                completed_at__date__lte=form.cleaned_data["date_to"]
            )
    monthly_chart, daily_chart, yield_chart = _chart_data(chart_records)
    fresh_grams = sum((record.fresh_quantity_grams for record in completed), Decimal("0"))
    dried_grams = sum((record.dried_quantity_grams for record in completed), Decimal("0"))
    context = {
        "records": records[:8],
        "record_count": records.count(),
        "not_started_count": records.filter(
            status=DryingStatus.NOT_STARTED
        ).count(),
        "in_progress_count": records.filter(
            status=DryingStatus.IN_PROGRESS
        ).count(),
        "completed_count": len(completed),
        "fresh_total_kg": _format_kg(fresh_grams),
        "dried_total_kg": _format_kg(dried_grams),
        "weight_loss_kg": _format_kg(fresh_grams - dried_grams),
        "average_yield": (
            (dried_grams / fresh_grams * Decimal("100")).quantize(Decimal("0.01"))
            if fresh_grams
            else Decimal("0.00")
        ),
        "form": form,
        "monthly_chart": monthly_chart,
        "daily_chart": daily_chart,
        "yield_chart": yield_chart,
    }
    return render(request, "drying/dashboard.html", context)


@login_required
def drying_history(request):
    if not _can_manage(request.user):
        return _access_denied(request)
    form = DryingHistoryFilterForm(request.GET or None, user=request.user)
    records = visible_drying_records_for(request.user)
    if form.is_valid():
        cleaned = form.cleaned_data
        search = cleaned["search"].strip()
        if search:
            query = (
                Q(harvest_record__plot__name__icontains=search)
                | Q(machine_identifier__icontains=search)
                | Q(harvest_record__quality_grade__icontains=search)
            )
            code = search.upper()
            if code.startswith("DRY-"):
                code = code[4:]
            if code.isdigit():
                query |= Q(pk=int(code))
            if code.startswith("HRV-"):
                harvest_id = code[4:]
                if harvest_id.isdigit():
                    query |= Q(harvest_record_id=int(harvest_id))
            records = records.filter(query)
        if cleaned["date_from"]:
            records = records.filter(
                harvest_record__harvest_date__gte=cleaned["date_from"]
            )
        if cleaned["date_to"]:
            records = records.filter(
                harvest_record__harvest_date__lte=cleaned["date_to"]
            )
        if cleaned["plot"]:
            records = records.filter(harvest_record__plot=cleaned["plot"])
        if cleaned["status"]:
            records = records.filter(status=cleaned["status"])
    elif request.GET:
        records = records.none()

    yield_min = form.cleaned_data.get("yield_min") if form.is_valid() else None
    yield_max = form.cleaned_data.get("yield_max") if form.is_valid() else None
    if yield_min is not None or yield_max is not None:
        matching = []
        for record in records:
            value = record.yield_percentage
            if value is not None and (
                yield_min is None or value >= yield_min
            ) and (yield_max is None or value <= yield_max):
                matching.append(record.pk)
        records = records.filter(pk__in=matching)

    page_obj = Paginator(records, 20).get_page(request.GET.get("page"))
    for record in page_obj.object_list:
        record.can_edit_record = _can_edit(request.user, record)
    return render(
        request,
        "drying/history.html",
        {
            "form": form,
            "page_obj": page_obj,
            "can_create": eligible_harvests_for(request.user)
            .filter(drying_record__isnull=True)
            .exists(),
        },
    )


@login_required
def drying_create(request):
    if not _can_manage(request.user):
        return _access_denied(request)
    if request.method == "POST":
        form = DryingRecordForm(request.POST, user=request.user)
        if form.is_valid():
            try:
                with transaction.atomic():
                    record = form.save(commit=False)
                    record.recorded_by = request.user
                    if request.user.role == User.Role.SUPERVISOR:
                        record.updated_by = request.user
                    record.full_clean()
                    record.save()
            except IntegrityError:
                harvest_id = form.cleaned_data["harvest_record"].pk
                if DryingRecord.objects.filter(
                    harvest_record_id=harvest_id
                ).exists():
                    form.add_error(
                        "harvest_record",
                        "A drying batch already exists for this harvest.",
                    )
                else:
                    raise
            else:
                messages.success(
                    request,
                    f"{record.drying_code} was created for the complete harvest.",
                )
                return redirect("drying:detail", pk=record.pk)
    else:
        initial = {}
        raw_harvest_id = request.GET.get("harvest")
        try:
            harvest_id = int(raw_harvest_id)
        except (TypeError, ValueError):
            harvest_id = None
        if harvest_id and eligible_harvests_for(request.user).filter(
            pk=harvest_id,
            drying_record__isnull=True,
        ).exists():
            initial["harvest_record"] = harvest_id
        form = DryingRecordForm(user=request.user, initial=initial)
    return render(
        request,
        "drying/form.html",
        {"form": form, "is_create": True},
    )


@login_required
def drying_detail(request, pk):
    if not _can_manage(request.user):
        return _access_denied(request)
    record = get_object_or_404(visible_drying_records_for(request.user), pk=pk)
    return render(
        request,
        "drying/detail.html",
        {
            "record": record,
            "can_edit": _can_edit(request.user, record),
            "can_delete": request.user.role == User.Role.FARMER,
        },
    )


@login_required
def drying_update(request, pk):
    if not _can_manage(request.user):
        return _access_denied(request)
    records = visible_drying_records_for(request.user)
    if request.user.role == User.Role.SUPERVISOR:
        records = records.filter(recorded_by=request.user)
    record = get_object_or_404(records, pk=pk)
    if request.method == "POST":
        with transaction.atomic():
            locked_record = lock_drying_stock([record.pk]).get(record.pk)
            if locked_record is None:
                return _access_denied(request)
            form = DryingRecordForm(
                request.POST,
                instance=locked_record,
                user=request.user,
            )
            if form.is_valid():
                updated = form.save(commit=False)
                updated.updated_by = request.user
                updated.full_clean()
                updated.save()
                messages.success(request, f"{updated.drying_code} was updated.")
                return redirect("drying:detail", pk=updated.pk)
    else:
        form = DryingRecordForm(instance=record, user=request.user)
    return render(
        request,
        "drying/form.html",
        {"form": form, "is_create": False, "record": record},
    )


@login_required
def drying_delete(request, pk):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)
    record = get_object_or_404(
        visible_drying_records_for(request.user),
        pk=pk,
    )
    if request.method == "POST":
        if request.POST.get("confirm") != "yes":
            messages.error(request, "Confirm the deletion to continue.")
            return redirect("drying:detail", pk=record.pk)
        try:
            with transaction.atomic():
                lock_drying_stock([record.pk])
                record.delete()
        except ProtectedError:
            messages.error(
                request,
                "This drying batch has linked sales and cannot be deleted.",
            )
            return redirect("drying:detail", pk=record.pk)
        messages.success(request, f"{record.drying_code} was deleted.")
        return redirect("drying:history")
    if request.method != "GET":
        return _access_denied(request)
    return render(
        request,
        "drying/confirm_delete.html",
        {"record": record},
    )


@login_required
def drying_stock(request):
    if not _can_manage(request.user):
        return _access_denied(request)
    records = visible_drying_records_for(request.user).filter(
        status=DryingStatus.COMPLETED
    )
    return render(
        request,
        "drying/stock.html",
        {"records": records, "as_of": timezone.localdate()},
    )
