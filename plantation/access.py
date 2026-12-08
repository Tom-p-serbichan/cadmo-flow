from accounts.models import User

from .models import FertilizerApplication, MaintenanceActivity, Plot


def visible_plots_for(user):
    plots = Plot.objects.all()
    if user.role == User.Role.FARMER:
        return plots
    if user.role == User.Role.SUPERVISOR:
        return plots.filter(work_tasks__assigned_supervisor=user).distinct()
    return plots.none()


def visible_fertilizer_for(user):
    applications = FertilizerApplication.objects.select_related(
        "plot",
        "applied_by",
    )
    if user.role == User.Role.FARMER:
        return applications
    if user.role == User.Role.SUPERVISOR:
        return applications.filter(plot__in=visible_plots_for(user))
    return applications.none()


def visible_activities_for(user):
    activities = MaintenanceActivity.objects.select_related(
        "plot",
        "related_task",
        "recorded_by",
    ).prefetch_related("workers__user")
    if user.role == User.Role.FARMER:
        return activities
    if user.role == User.Role.SUPERVISOR:
        return activities.filter(plot__in=visible_plots_for(user))
    return activities.none()
