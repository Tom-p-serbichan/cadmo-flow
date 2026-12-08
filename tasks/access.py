from datetime import timedelta

from django.db.models import Count, Q
from django.utils import timezone

from accounts.models import User

from .models import WorkTask


def visible_tasks_for(user):
    tasks = WorkTask.objects.select_related(
        "assigned_supervisor",
        "created_by",
        "plot",
    )
    if user.role == User.Role.FARMER:
        return tasks
    if user.role == User.Role.SUPERVISOR:
        return tasks.filter(assigned_supervisor=user)
    if user.role == User.Role.WORKER:
        return tasks.filter(assignments__worker__user=user).distinct()
    return tasks.none()


def task_dashboard_context(user):
    today = timezone.localdate()
    tasks = visible_tasks_for(user)
    summary = tasks.aggregate(
        total=Count("pk", distinct=True),
        pending=Count(
            "pk",
            filter=Q(status=WorkTask.Status.PENDING),
            distinct=True,
        ),
        in_progress=Count(
            "pk",
            filter=Q(status=WorkTask.Status.IN_PROGRESS),
            distinct=True,
        ),
        completed=Count(
            "pk",
            filter=Q(status=WorkTask.Status.COMPLETED),
            distinct=True,
        ),
    )
    summary["overdue"] = tasks.filter(
        deadline__lt=today,
    ).exclude(
        status__in=(WorkTask.Status.COMPLETED, WorkTask.Status.CANCELLED)
    ).count()
    today_assignments = (
        tasks.filter(start_date=today)
        .exclude(status=WorkTask.Status.CANCELLED)
        .prefetch_related("assignments__worker__user")[:5]
    )
    upcoming_deadlines = (
        tasks.filter(deadline__gte=today, deadline__lte=today + timedelta(days=7))
        .exclude(status__in=(WorkTask.Status.COMPLETED, WorkTask.Status.CANCELLED))
        .order_by("deadline", "pk")
        .prefetch_related("assignments__worker__user")[:5]
    )
    assigned_tasks = (
        tasks.exclude(status=WorkTask.Status.CANCELLED)
        .order_by("deadline", "pk")
        .prefetch_related("assignments__worker__user")[:5]
    )
    return {
        "task_today": today,
        "task_summary": summary,
        "today_assignments": today_assignments,
        "upcoming_deadlines": upcoming_deadlines,
        "assigned_tasks": assigned_tasks,
    }
