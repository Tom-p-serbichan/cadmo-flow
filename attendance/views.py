from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.forms import formset_factory
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from workers.models import Worker

from .forms import (
    AttendanceDateForm,
    AttendanceEditForm,
    AttendanceEntryForm,
    AttendanceHistoryFilterForm,
    MonthlyAttendanceForm,
)
from .models import Attendance


def _access_denied(request):
    return render(request, "errors/403.html", status=403)


def _records_for_user(user):
    records = Attendance.objects.select_related(
        "worker__user",
        "worker__assigned_supervisor",
        "created_by",
    )
    if user.role == User.Role.FARMER:
        return records
    if user.role == User.Role.SUPERVISOR:
        return records.filter(worker__assigned_supervisor=user)
    if user.role == User.Role.WORKER:
        return records.filter(worker__user=user)
    return records.none()


def _workers_for_user(user):
    workers = Worker.objects.select_related("user", "assigned_supervisor")
    if user.role == User.Role.FARMER:
        return workers
    if user.role == User.Role.SUPERVISOR:
        return workers.filter(assigned_supervisor=user)
    if user.role == User.Role.WORKER:
        return workers.filter(user=user)
    return workers.none()


def _active_workers_for_marking(user):
    workers = _workers_for_user(user).filter(
        employment_status=Worker.EmploymentStatus.ACTIVE,
        user__is_active=True,
    )
    return workers.order_by(
        "user__first_name",
        "user__last_name",
        "user__username",
        "pk",
    )


def _next_month(month_start):
    if month_start.month == 12:
        return month_start.replace(year=month_start.year + 1, month=1)
    return month_start.replace(month=month_start.month + 1)


@login_required
def attendance_dashboard(request):
    if request.user.role == User.Role.WORKER:
        return redirect("attendance:history")
    if request.user.role not in (User.Role.FARMER, User.Role.SUPERVISOR):
        return _access_denied(request)

    active_workers = _active_workers_for_marking(request.user)
    today = timezone.localdate()
    today_records = _records_for_user(request.user).filter(
        worker__in=active_workers,
        attendance_date=today,
    )
    summary = today_records.aggregate(
        present=Count("pk", filter=Q(status=Attendance.Status.PRESENT)),
        absent=Count("pk", filter=Q(status=Attendance.Status.ABSENT)),
        half_day=Count("pk", filter=Q(status=Attendance.Status.HALF_DAY)),
    )
    return render(
        request,
        "attendance/dashboard.html",
        {
            "today": today,
            "total_active_workers": active_workers.count(),
            "present_today": summary["present"],
            "absent_today": summary["absent"],
            "half_day_today": summary["half_day"],
            "recent_records": _records_for_user(request.user)[:8],
        },
    )


@login_required
def mark_attendance(request):
    if request.user.role not in (User.Role.FARMER, User.Role.SUPERVISOR):
        return _access_denied(request)

    date_data = request.POST if request.method == "POST" else request.GET
    if request.method == "POST" or "attendance_date" in date_data:
        date_form = AttendanceDateForm(date_data)
    else:
        date_form = AttendanceDateForm(initial={"attendance_date": timezone.localdate()})

    date_valid = date_form.is_valid()
    selected_date = (
        date_form.cleaned_data["attendance_date"]
        if date_valid
        else timezone.localdate()
    )
    workers = list(_active_workers_for_marking(request.user))
    existing_records = {
        record.worker_id: record
        for record in _records_for_user(request.user)
        .filter(worker__in=workers, attendance_date=selected_date)
    }
    initial = [
        {
            "worker_id": worker.pk,
            "status": existing_records[worker.pk].status
            if worker.pk in existing_records
            else "",
            "remarks": existing_records[worker.pk].remarks
            if worker.pk in existing_records
            else "",
        }
        for worker in workers
    ]
    EntryFormSet = formset_factory(AttendanceEntryForm, extra=0)
    formset = EntryFormSet(
        request.POST if request.method == "POST" else None,
        initial=initial,
        prefix="entries",
    )
    submission_error = None

    if request.method == "POST":
        entries_valid = formset.is_valid()
        if date_valid and entries_valid:
            expected_worker_ids = {worker.pk for worker in workers}
            submitted_worker_ids = [
                form.cleaned_data["worker_id"] for form in formset.forms
            ]
            if (
                len(submitted_worker_ids) != len(expected_worker_ids)
                or set(submitted_worker_ids) != expected_worker_ids
            ):
                submission_error = (
                    "The worker list changed or contains invalid entries. "
                    "Reload the page and try again."
                )
            elif not workers:
                submission_error = "There are no active assigned workers to mark."
            else:
                with transaction.atomic():
                    workers_by_id = {worker.pk: worker for worker in workers}
                    for form in formset.forms:
                        worker = workers_by_id[form.cleaned_data["worker_id"]]
                        attendance, created = Attendance.objects.get_or_create(
                            worker=worker,
                            attendance_date=selected_date,
                            defaults={
                                "status": form.cleaned_data["status"],
                                "remarks": form.cleaned_data["remarks"],
                                "created_by": request.user,
                            },
                        )
                        if not created:
                            attendance.status = form.cleaned_data["status"]
                            attendance.remarks = form.cleaned_data["remarks"]
                            attendance.save(
                                update_fields=("status", "remarks", "updated_at")
                            )
                messages.success(
                    request,
                    f"Attendance saved for {len(workers)} worker(s) on "
                    f"{selected_date:%d %b %Y}.",
                )
                return redirect(
                    f"{reverse('attendance:mark')}?attendance_date={selected_date.isoformat()}"
                )
        if submission_error:
            messages.error(request, submission_error)
        elif not date_valid:
            messages.error(request, "Select a valid attendance date.")
        else:
            messages.error(request, "Correct the attendance entries and try again.")

    return render(
        request,
        "attendance/mark.html",
        {
            "date_form": date_form,
            "selected_date": selected_date,
            "workers": workers,
            "formset": formset,
            "attendance_rows": [
                {"worker": worker, "form": form}
                for worker, form in zip(workers, formset.forms)
            ],
            "submission_error": submission_error,
        },
    )


@login_required
def attendance_history(request):
    if request.user.role not in (
        User.Role.FARMER,
        User.Role.SUPERVISOR,
        User.Role.WORKER,
    ):
        return _access_denied(request)

    filters = AttendanceHistoryFilterForm(request.GET or None)
    filters.fields["worker"].queryset = _workers_for_user(request.user).order_by(
        "user__first_name",
        "user__last_name",
        "user__username",
    )
    records = _records_for_user(request.user)
    if filters.is_valid():
        cleaned = filters.cleaned_data
        if cleaned["date"]:
            records = records.filter(attendance_date=cleaned["date"])
        if cleaned["worker"]:
            records = records.filter(worker=cleaned["worker"])
        if cleaned["status"]:
            records = records.filter(status=cleaned["status"])
        if cleaned["month"]:
            start = cleaned["month"].replace(day=1)
            records = records.filter(
                attendance_date__gte=start,
                attendance_date__lt=_next_month(start),
            )

    page_obj = Paginator(records, 30).get_page(request.GET.get("page"))
    return render(
        request,
        "attendance/history.html",
        {
            "filters": filters,
            "page_obj": page_obj,
            "show_worker_filter": True,
            "can_edit_attendance": request.user.role
            in (User.Role.FARMER, User.Role.SUPERVISOR),
            "can_delete_attendance": request.user.role == User.Role.FARMER,
        },
    )


@login_required
def worker_history_index(request):
    if request.user.role not in (
        User.Role.FARMER,
        User.Role.SUPERVISOR,
        User.Role.WORKER,
    ):
        return _access_denied(request)
    if request.user.role == User.Role.WORKER:
        worker = get_object_or_404(Worker, user=request.user)
        return redirect("attendance:worker_history", worker_id=worker.pk)

    workers = _workers_for_user(request.user).order_by(
        "user__first_name",
        "user__last_name",
        "user__username",
    )
    return render(request, "attendance/workers.html", {"workers": workers})


@login_required
def worker_attendance_history(request, worker_id):
    worker = get_object_or_404(_workers_for_user(request.user), pk=worker_id)
    records = _records_for_user(request.user).filter(worker=worker)
    filters = AttendanceHistoryFilterForm(request.GET or None)
    filters.fields["worker"].queryset = Worker.objects.filter(pk=worker.pk)
    if filters.is_valid():
        cleaned = filters.cleaned_data
        if cleaned["date"]:
            records = records.filter(attendance_date=cleaned["date"])
        if cleaned["status"]:
            records = records.filter(status=cleaned["status"])
        if cleaned["month"]:
            start = cleaned["month"].replace(day=1)
            records = records.filter(
                attendance_date__gte=start,
                attendance_date__lt=_next_month(start),
            )

    page_obj = Paginator(records, 30).get_page(request.GET.get("page"))
    return render(
        request,
        "attendance/history.html",
        {
            "filters": filters,
            "page_obj": page_obj,
            "worker": worker,
            "show_worker_filter": False,
            "can_edit_attendance": request.user.role
            in (User.Role.FARMER, User.Role.SUPERVISOR),
            "can_delete_attendance": request.user.role == User.Role.FARMER,
        },
    )


@login_required
def monthly_attendance_report(request):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)

    report_form = MonthlyAttendanceForm(request.GET or None)
    report = None
    if request.GET and report_form.is_valid():
        worker = report_form.cleaned_data["worker"]
        start = report_form.cleaned_data["month"].replace(day=1)
        records = Attendance.objects.filter(
            worker=worker,
            attendance_date__gte=start,
            attendance_date__lt=_next_month(start),
        )
        totals = records.aggregate(
            present=Count("pk", filter=Q(status=Attendance.Status.PRESENT)),
            half_day=Count("pk", filter=Q(status=Attendance.Status.HALF_DAY)),
            absent=Count("pk", filter=Q(status=Attendance.Status.ABSENT)),
        )
        totals["working_days"] = Decimal(totals["present"]) + (
            Decimal(totals["half_day"]) * Decimal("0.5")
        )
        report = {"worker": worker, "month": start, **totals}

    return render(
        request,
        "attendance/monthly_report.html",
        {"report_form": report_form, "report": report},
    )


@login_required
def edit_attendance(request, attendance_id):
    if request.user.role not in (User.Role.FARMER, User.Role.SUPERVISOR):
        return _access_denied(request)

    attendance = get_object_or_404(
        _records_for_user(request.user),
        pk=attendance_id,
    )
    if request.method == "POST":
        form = AttendanceEditForm(request.POST, instance=attendance)
        if form.is_valid():
            form.save()
            messages.success(request, "Attendance record updated.")
            return redirect("attendance:history")
    else:
        form = AttendanceEditForm(instance=attendance)

    return render(
        request,
        "attendance/edit.html",
        {"form": form, "attendance": attendance},
    )


@login_required
def delete_attendance(request, attendance_id):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)

    attendance = get_object_or_404(Attendance, pk=attendance_id)
    if request.method == "POST":
        attendance.delete()
        messages.success(request, "Attendance record deleted.")
        return redirect("attendance:history")
    return render(
        request,
        "attendance/confirm_delete.html",
        {"attendance": attendance},
    )
