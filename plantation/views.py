from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render

from accounts.models import User
from harvest.access import visible_harvests_for
from harvest.models import HarvestRecord
from tasks.access import visible_tasks_for

from .access import (
    visible_activities_for,
    visible_fertilizer_for,
    visible_plots_for,
)
from .forms import (
    FertilizerApplicationForm,
    FertilizerFilterForm,
    MaintenanceActivityForm,
    MaintenanceFilterForm,
    PlotFilterForm,
    PlotForm,
)
from .models import FertilizerApplication, MaintenanceActivity, Plot


def _access_denied(request):
    return render(request, "errors/403.html", status=403)


def _can_view_plantation(user):
    return user.role in (User.Role.FARMER, User.Role.SUPERVISOR)


def _authorized_plot_id(user, raw_plot_id):
    try:
        plot_id = int(raw_plot_id)
    except (TypeError, ValueError):
        return None
    if visible_plots_for(user).filter(pk=plot_id).exists():
        return plot_id
    return None


@login_required
def plantation_overview(request):
    if not _can_view_plantation(request.user):
        return _access_denied(request)

    plots = visible_plots_for(request.user)
    plot_summaries = plots.annotate(
        maintenance_count=Count("maintenance_activities", distinct=True),
        fertilizer_count=Count("fertilizer_applications", distinct=True),
    )
    plant_total = plots.exclude(plant_count__isnull=True).aggregate(
        total=Sum("plant_count")
    )["total"]
    context = {
        "total_plots": plots.count(),
        "active_plots": plots.filter(is_active=True).count(),
        "total_area": plots.aggregate(total=Sum("area_acres"))["total"]
        or Decimal("0.00"),
        "total_plants": plant_total,
        "plot_summaries": plot_summaries[:10],
        "recent_activities": visible_activities_for(request.user)[:6],
        "recent_fertilizer": visible_fertilizer_for(request.user)[:6],
        "can_manage_plots": request.user.role == User.Role.FARMER,
        "can_record_activities": True,
    }
    return render(request, "plantation/overview.html", context)


@login_required
def plot_list(request):
    if not _can_view_plantation(request.user):
        return _access_denied(request)

    filters = PlotFilterForm(request.GET or None)
    plots = visible_plots_for(request.user)
    if filters.is_valid():
        search = filters.cleaned_data["search"].strip()
        if search:
            search_query = (
                Q(name__icontains=search)
                | Q(soil_type__icontains=search)
                | Q(cardamom_variety__icontains=search)
            )
            plot_number = search.upper()
            if plot_number.startswith("PLT-"):
                plot_number = plot_number[4:]
            if plot_number.isdigit():
                search_query |= Q(pk=int(plot_number))
            plots = plots.filter(search_query)
        if filters.cleaned_data["status"] == "active":
            plots = plots.filter(is_active=True)
        elif filters.cleaned_data["status"] == "inactive":
            plots = plots.filter(is_active=False)

    page_obj = Paginator(plots, 20).get_page(request.GET.get("page"))
    return render(
        request,
        "plantation/plot_list.html",
        {
            "filters": filters,
            "page_obj": page_obj,
            "can_manage_plots": request.user.role == User.Role.FARMER,
        },
    )


@login_required
def plot_create(request):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)
    if request.method == "POST":
        form = PlotForm(request.POST)
        if form.is_valid():
            plot = form.save(commit=False)
            plot.created_by = request.user
            plot.full_clean()
            plot.save()
            messages.success(request, f"{plot.plot_code} was created.")
            return redirect("plantation:plot_detail", pk=plot.pk)
    else:
        form = PlotForm()
    return render(
        request,
        "plantation/plot_form.html",
        {"form": form, "is_create": True},
    )


@login_required
def plot_update(request, pk):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)
    plot = get_object_or_404(Plot, pk=pk)
    if request.method == "POST":
        form = PlotForm(request.POST, instance=plot)
        if form.is_valid():
            plot = form.save(commit=False)
            plot.full_clean()
            plot.save()
            messages.success(request, f"{plot.plot_code} was updated.")
            return redirect("plantation:plot_detail", pk=plot.pk)
    else:
        form = PlotForm(instance=plot)
    return render(
        request,
        "plantation/plot_form.html",
        {"form": form, "is_create": False, "plot": plot},
    )


@login_required
def plot_toggle_status(request, pk):
    if request.user.role != User.Role.FARMER or request.method != "POST":
        return _access_denied(request)
    plot = get_object_or_404(Plot, pk=pk)
    plot.is_active = not plot.is_active
    plot.save(update_fields=("is_active", "updated_at"))
    new_status = "activated" if plot.is_active else "deactivated"
    messages.success(request, f"{plot.plot_code} was {new_status}.")
    return redirect("plantation:plot_detail", pk=plot.pk)


@login_required
def plot_detail(request, pk):
    if not _can_view_plantation(request.user):
        return _access_denied(request)
    plot = get_object_or_404(visible_plots_for(request.user), pk=pk)
    activities = visible_activities_for(request.user).filter(plot=plot)
    fertilizer_records = visible_fertilizer_for(request.user).filter(plot=plot)
    harvests = visible_harvests_for(request.user).filter(plot=plot)
    tasks = visible_tasks_for(request.user).filter(plot=plot)
    unit_labels = dict(HarvestRecord.QuantityUnit.choices)
    harvest_totals = [
        {
            "unit": row["quantity_unit"],
            "unit_label": unit_labels[row["quantity_unit"]],
            "total": row["total"],
        }
        for row in harvests.values("quantity_unit")
        .annotate(total=Sum("quantity"))
        .order_by("quantity_unit")
    ]
    monthly_production = list(
        harvests.values(
            "harvest_date__year",
            "harvest_date__month",
            "quantity_unit",
        )
        .annotate(total=Sum("quantity"))
        .order_by("-harvest_date__year", "-harvest_date__month", "quantity_unit")
    )
    for row in monthly_production:
        row["month_label"] = (
            f"{row['harvest_date__year']}-{row['harvest_date__month']:02d}"
        )
        row["unit_label"] = unit_labels[row["quantity_unit"]]
    return render(
        request,
        "plantation/plot_detail.html",
        {
            "plot": plot,
            "recent_activities": activities[:8],
            "fertilizer_records": fertilizer_records[:8],
            "harvest_totals": harvest_totals,
            "latest_harvest": harvests.first(),
            "harvest_history": harvests[:8],
            "monthly_production": monthly_production[:12],
            "related_tasks": tasks.order_by("-start_date", "-pk")[:6],
            "can_manage_plots": request.user.role == User.Role.FARMER,
            "can_record_activities": request.user.role
            in (User.Role.FARMER, User.Role.SUPERVISOR),
        },
    )


@login_required
def fertilizer_list(request):
    if not _can_view_plantation(request.user):
        return _access_denied(request)
    filters = FertilizerFilterForm(request.GET or None, user=request.user)
    applications = visible_fertilizer_for(request.user)
    if filters.is_valid():
        cleaned = filters.cleaned_data
        if cleaned["plot"]:
            applications = applications.filter(plot=cleaned["plot"])
        if cleaned["date_from"]:
            applications = applications.filter(
                application_date__gte=cleaned["date_from"]
            )
        if cleaned["date_to"]:
            applications = applications.filter(
                application_date__lte=cleaned["date_to"]
            )

    usage_by_unit = (
        applications.values("quantity_unit")
        .annotate(total_quantity=Sum("quantity"))
        .order_by("quantity_unit")
    )
    page_obj = Paginator(applications, 30).get_page(request.GET.get("page"))
    return render(
        request,
        "plantation/fertilizer_list.html",
        {
            "filters": filters,
            "page_obj": page_obj,
            "usage_by_unit": usage_by_unit,
            "can_add_fertilizer": True,
            "can_edit_fertilizer": request.user.role == User.Role.FARMER,
        },
    )


@login_required
def fertilizer_create(request):
    if request.user.role not in (User.Role.FARMER, User.Role.SUPERVISOR):
        return _access_denied(request)
    if request.method == "POST":
        form = FertilizerApplicationForm(request.POST, user=request.user)
        if form.is_valid():
            application = form.save(commit=False)
            application.applied_by = request.user
            application.full_clean()
            application.save()
            messages.success(
                request,
                f"{application.application_code} was recorded.",
            )
            return redirect("plantation:fertilizer_list")
    else:
        initial = {}
        plot_id = _authorized_plot_id(request.user, request.GET.get("plot"))
        if plot_id:
            initial["plot"] = plot_id
        form = FertilizerApplicationForm(user=request.user, initial=initial)
    return render(
        request,
        "plantation/fertilizer_form.html",
        {"form": form, "is_create": True},
    )


@login_required
def fertilizer_update(request, pk):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)
    application = get_object_or_404(FertilizerApplication, pk=pk)
    if request.method == "POST":
        form = FertilizerApplicationForm(
            request.POST,
            instance=application,
            user=request.user,
        )
        if form.is_valid():
            application = form.save(commit=False)
            application.full_clean()
            application.save()
            messages.success(
                request,
                f"{application.application_code} was updated.",
            )
            return redirect("plantation:fertilizer_list")
    else:
        form = FertilizerApplicationForm(instance=application, user=request.user)
    return render(
        request,
        "plantation/fertilizer_form.html",
        {
            "form": form,
            "is_create": False,
            "application": application,
        },
    )


@login_required
def maintenance_list(request):
    if not _can_view_plantation(request.user):
        return _access_denied(request)
    filters = MaintenanceFilterForm(request.GET or None, user=request.user)
    activities = visible_activities_for(request.user)
    if filters.is_valid():
        cleaned = filters.cleaned_data
        if cleaned["plot"]:
            activities = activities.filter(plot=cleaned["plot"])
        if cleaned["activity_type"]:
            activities = activities.filter(activity_type=cleaned["activity_type"])
        if cleaned["date_from"]:
            activities = activities.filter(activity_date__gte=cleaned["date_from"])
        if cleaned["date_to"]:
            activities = activities.filter(activity_date__lte=cleaned["date_to"])

    page_obj = Paginator(activities, 30).get_page(request.GET.get("page"))
    return render(
        request,
        "plantation/maintenance_list.html",
        {
            "filters": filters,
            "page_obj": page_obj,
            "can_add_activity": True,
            "can_edit_activity": request.user.role == User.Role.FARMER,
        },
    )


@login_required
def maintenance_create(request):
    if request.user.role not in (User.Role.FARMER, User.Role.SUPERVISOR):
        return _access_denied(request)
    if request.method == "POST":
        form = MaintenanceActivityForm(request.POST, user=request.user)
        if form.is_valid():
            with transaction.atomic():
                activity = form.save(commit=False)
                activity.recorded_by = request.user
                activity.full_clean()
                activity.save()
                form.save_m2m()
            messages.success(request, f"{activity.activity_code} was recorded.")
            return redirect("plantation:maintenance_list")
    else:
        initial = {}
        plot_id = _authorized_plot_id(request.user, request.GET.get("plot"))
        if plot_id:
            initial["plot"] = plot_id
        form = MaintenanceActivityForm(user=request.user, initial=initial)
    return render(
        request,
        "plantation/maintenance_form.html",
        {"form": form, "is_create": True},
    )


@login_required
def maintenance_update(request, pk):
    if request.user.role not in (User.Role.FARMER, User.Role.SUPERVISOR):
        return _access_denied(request)
    activities = visible_activities_for(request.user)
    if request.user.role == User.Role.SUPERVISOR:
        activities = activities.filter(recorded_by=request.user)
    activity = get_object_or_404(activities, pk=pk)
    if request.method == "POST":
        form = MaintenanceActivityForm(
            request.POST,
            instance=activity,
            user=request.user,
        )
        if form.is_valid():
            with transaction.atomic():
                activity = form.save(commit=False)
                activity.full_clean()
                activity.save()
                form.save_m2m()
            messages.success(request, f"{activity.activity_code} was updated.")
            return redirect("plantation:maintenance_list")
    else:
        form = MaintenanceActivityForm(instance=activity, user=request.user)
    return render(
        request,
        "plantation/maintenance_form.html",
        {
            "form": form,
            "is_create": False,
            "activity": activity,
        },
    )
