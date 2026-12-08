from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.models import User
from attendance.models import Attendance
from harvest.models import HarvestRecord

from .access import task_dashboard_context, visible_tasks_for
from .forms import (
    TaskFilterForm,
    TaskProgressForm,
    WorkerTaskUpdateForm,
    WorkTaskForm,
)
from .models import TaskActivity, TaskAssignment, WorkTask


def _access_denied(request):
    return render(request, "errors/403.html", status=403)


def _record_status_change(task, actor, new_status, remarks=""):
    old_status = task.status
    if old_status == new_status:
        return False
    task.status = new_status
    task.save(update_fields=("status", "updated_at"))
    TaskActivity.objects.create(
        task=task,
        actor=actor,
        event_type=TaskActivity.EventType.STATUS_CHANGED,
        from_status=old_status,
        to_status=new_status,
        remarks=remarks.strip(),
    )
    return True


def _task_assignments_for_view(task, user):
    assignments = task.assignments.select_related(
        "worker__user",
        "worker__assigned_supervisor",
    )
    if user.role == User.Role.WORKER:
        assignments = assignments.filter(worker__user=user)
    assignments = list(assignments)
    attendance_records = Attendance.objects.filter(
        worker_id__in=[assignment.worker_id for assignment in assignments],
        attendance_date=task.start_date,
    )
    attendance_by_worker = {
        attendance.worker_id: attendance for attendance in attendance_records
    }
    for assignment in assignments:
        assignment.attendance_record = attendance_by_worker.get(
            assignment.worker_id
        )
    return assignments


def _task_detail_context(request, task, progress_form=None, worker_update_form=None):
    activities = task.activity.select_related("actor")
    if request.user.role == User.Role.WORKER:
        activities = activities.filter(
            Q(actor__role__in=(User.Role.FARMER, User.Role.SUPERVISOR))
            | Q(actor=request.user)
        )
    if progress_form is None and request.user.role == User.Role.SUPERVISOR:
        progress_form = TaskProgressForm(task=task)
    if worker_update_form is None and request.user.role == User.Role.WORKER:
        worker_update_form = WorkerTaskUpdateForm()
    harvest_records = HarvestRecord.objects.filter(
        related_task=task
    ).select_related(
        "plot",
        "recorded_by",
    ).prefetch_related(
        "workers__user"
    )
    if request.user.role == User.Role.WORKER:
        harvest_records = harvest_records.filter(
            workers__user=request.user
        ).distinct()
    return {
        "task": task,
        "assignments": _task_assignments_for_view(task, request.user),
        "activities": activities,
        "can_edit_task": request.user.role == User.Role.FARMER,
        "can_cancel_task": (
            request.user.role == User.Role.FARMER
            and task.status
            not in (WorkTask.Status.COMPLETED, WorkTask.Status.CANCELLED)
        ),
        "can_update_progress": (
            request.user.role == User.Role.SUPERVISOR
            and task.status
            not in (WorkTask.Status.COMPLETED, WorkTask.Status.CANCELLED)
        ),
        "can_submit_worker_update": (
            request.user.role == User.Role.WORKER
            and task.status
            not in (WorkTask.Status.COMPLETED, WorkTask.Status.CANCELLED)
        ),
        "progress_form": progress_form,
        "worker_update_form": worker_update_form,
        "harvest_records": harvest_records,
    }


@login_required
def task_dashboard(request):
    if request.user.role not in (
        User.Role.FARMER,
        User.Role.SUPERVISOR,
        User.Role.WORKER,
    ):
        return _access_denied(request)

    filters = TaskFilterForm(request.GET or None)
    tasks = visible_tasks_for(request.user).prefetch_related(
        "assignments__worker__user"
    )
    if filters.is_valid():
        cleaned = filters.cleaned_data
        search = cleaned["search"].strip()
        if search:
            search_query = Q(title__icontains=search) | Q(
                description__icontains=search
            )
            task_number = search.upper()
            if task_number.startswith("TSK-"):
                task_number = task_number[4:]
            if task_number.isdigit():
                search_query |= Q(pk=int(task_number))
            tasks = tasks.filter(search_query)
        if cleaned["status"] == "overdue":
            tasks = tasks.filter(deadline__lt=timezone.localdate()).exclude(
                status__in=(WorkTask.Status.COMPLETED, WorkTask.Status.CANCELLED)
            )
        elif cleaned["status"]:
            tasks = tasks.filter(status=cleaned["status"])
        if cleaned["activity_type"]:
            tasks = tasks.filter(activity_type=cleaned["activity_type"])
        if cleaned["priority"]:
            tasks = tasks.filter(priority=cleaned["priority"])

    page_obj = Paginator(tasks.distinct(), 20).get_page(
        request.GET.get("page")
    )
    context = task_dashboard_context(request.user)
    context.update(
        {
            "filters": filters,
            "page_obj": page_obj,
            "can_create_task": request.user.role
            in (User.Role.FARMER, User.Role.SUPERVISOR),
        }
    )
    return render(request, "tasks/dashboard.html", context)


@login_required
def task_create(request):
    if request.user.role not in (User.Role.FARMER, User.Role.SUPERVISOR):
        return _access_denied(request)

    if request.method == "POST":
        form = WorkTaskForm(request.POST, user=request.user)
        if form.is_valid():
            with transaction.atomic():
                task = form.save(commit=False)
                task.created_by = request.user
                if request.user.role == User.Role.SUPERVISOR:
                    task.assigned_supervisor = request.user
                task.full_clean()
                task.save()
                TaskAssignment.objects.bulk_create(
                    [
                        TaskAssignment(task=task, worker=worker)
                        for worker in form.cleaned_data["workers"]
                    ]
                )
                TaskActivity.objects.create(
                    task=task,
                    actor=request.user,
                    event_type=TaskActivity.EventType.CREATED,
                    to_status=task.status,
                    remarks="Task created.",
                )
            messages.success(request, f"{task.task_code} was created.")
            return redirect("tasks:detail", task_id=task.pk)
    else:
        form = WorkTaskForm(user=request.user)

    return render(
        request,
        "tasks/form.html",
        {"form": form, "is_create": True},
    )


@login_required
def task_update(request, task_id):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)
    task = get_object_or_404(WorkTask, pk=task_id)
    if request.method == "POST":
        previous_status = task.status
        previous_workers = set(
            task.assignments.values_list("worker_id", flat=True)
        )
        previous_supervisor_id = task.assigned_supervisor_id
        form = WorkTaskForm(request.POST, instance=task, user=request.user)
        if form.is_valid():
            with transaction.atomic():
                task = form.save(commit=False)
                task.full_clean()
                task.save()

                selected_workers = list(form.cleaned_data["workers"])
                selected_worker_ids = {worker.pk for worker in selected_workers}
                task.assignments.exclude(worker_id__in=selected_worker_ids).delete()
                current_worker_ids = set(
                    task.assignments.values_list("worker_id", flat=True)
                )
                TaskAssignment.objects.bulk_create(
                    [
                        TaskAssignment(task=task, worker=worker)
                        for worker in selected_workers
                        if worker.pk not in current_worker_ids
                    ]
                )
                if task.status != previous_status:
                    TaskActivity.objects.create(
                        task=task,
                        actor=request.user,
                        event_type=TaskActivity.EventType.STATUS_CHANGED,
                        from_status=previous_status,
                        to_status=task.status,
                        remarks="Task updated by Farmer.",
                    )
                if (
                    previous_workers != selected_worker_ids
                    or previous_supervisor_id != task.assigned_supervisor_id
                ):
                    TaskActivity.objects.create(
                        task=task,
                        actor=request.user,
                        event_type=TaskActivity.EventType.ASSIGNMENT_CHANGED,
                        remarks="Worker or supervisor assignments updated.",
                    )
            messages.success(request, f"{task.task_code} was updated.")
            return redirect("tasks:detail", task_id=task.pk)
    else:
        form = WorkTaskForm(instance=task, user=request.user)

    return render(
        request,
        "tasks/form.html",
        {"form": form, "is_create": False, "task": task},
    )


@login_required
def task_detail(request, task_id):
    task = get_object_or_404(visible_tasks_for(request.user), pk=task_id)
    context = _task_detail_context(request, task)
    return render(request, "tasks/detail.html", context)


@login_required
def task_progress(request, task_id):
    if request.user.role != User.Role.SUPERVISOR:
        return _access_denied(request)
    if request.method != "POST":
        return _access_denied(request)

    task = get_object_or_404(visible_tasks_for(request.user), pk=task_id)
    form = TaskProgressForm(request.POST, task=task)
    if form.is_valid():
        with transaction.atomic():
            changed = _record_status_change(
                task,
                request.user,
                form.cleaned_data["status"],
                form.cleaned_data["remarks"],
            )
            if not changed:
                TaskActivity.objects.create(
                    task=task,
                    actor=request.user,
                    event_type=TaskActivity.EventType.PROGRESS,
                    remarks=form.cleaned_data["remarks"].strip(),
                )
        messages.success(request, "Task progress was updated.")
    else:
        messages.error(
            request,
            " ".join(
                error
                for errors in form.errors.values()
                for error in errors
            ),
        )
    return redirect("tasks:detail", task_id=task.pk)


@login_required
def task_worker_update(request, task_id):
    if request.user.role != User.Role.WORKER or request.method != "POST":
        return _access_denied(request)
    task = get_object_or_404(visible_tasks_for(request.user), pk=task_id)
    if task.status in (WorkTask.Status.COMPLETED, WorkTask.Status.CANCELLED):
        return _access_denied(request)

    form = WorkerTaskUpdateForm(request.POST)
    if form.is_valid():
        TaskActivity.objects.create(
            task=task,
            actor=request.user,
            event_type=TaskActivity.EventType.PROGRESS,
            remarks=form.cleaned_data["remarks"].strip(),
        )
        messages.success(request, "Your progress update was submitted.")
    else:
        messages.error(request, "Enter a valid progress update.")
    return redirect("tasks:detail", task_id=task.pk)


@login_required
def task_completion_request(request, task_id):
    if request.user.role != User.Role.WORKER or request.method != "POST":
        return _access_denied(request)
    task = get_object_or_404(visible_tasks_for(request.user), pk=task_id)
    if task.status in (WorkTask.Status.COMPLETED, WorkTask.Status.CANCELLED):
        return _access_denied(request)

    form = WorkerTaskUpdateForm(request.POST)
    if form.is_valid():
        TaskActivity.objects.create(
            task=task,
            actor=request.user,
            event_type=TaskActivity.EventType.COMPLETION_REQUESTED,
            remarks=form.cleaned_data["remarks"].strip(),
        )
        messages.success(
            request,
            "Your completion request was sent to the task supervisor.",
        )
    else:
        messages.error(request, "Add a note before requesting completion.")
    return redirect("tasks:detail", task_id=task.pk)


@login_required
def task_cancel(request, task_id):
    if request.user.role != User.Role.FARMER or request.method != "POST":
        return _access_denied(request)
    task = get_object_or_404(WorkTask, pk=task_id)
    if task.status in (WorkTask.Status.COMPLETED, WorkTask.Status.CANCELLED):
        messages.error(request, "Completed or cancelled tasks cannot be changed.")
        return redirect("tasks:detail", task_id=task.pk)
    with transaction.atomic():
        _record_status_change(
            task,
            request.user,
            WorkTask.Status.CANCELLED,
            "Task cancelled by Farmer.",
        )
    messages.success(request, f"{task.task_code} was cancelled.")
    return redirect("tasks:detail", task_id=task.pk)
