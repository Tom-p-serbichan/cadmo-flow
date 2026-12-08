from django.shortcuts import render
from accounts.models import User
from workers.models import Worker

from tasks.access import task_dashboard_context

from .decorators import role_required


@role_required(User.Role.FARMER)
def farmer_dashboard(request):
    return render(
        request,
        "dashboard/farmer.html",
        task_dashboard_context(request.user),
    )


@role_required(User.Role.SUPERVISOR)
def supervisor_dashboard(request):
    return render(
        request,
        "dashboard/supervisor.html",
        task_dashboard_context(request.user),
    )


@role_required(User.Role.WORKER)
def worker_dashboard(request):
    return render(
        request,
        "dashboard/worker.html",
        {
            **task_dashboard_context(request.user),
        },
    )
