from accounts.models import User
from plantation.access import visible_plots_for

from .models import HarvestRecord


def visible_harvests_for(user):
    records = HarvestRecord.objects.select_related(
        "plot",
        "supervisor",
        "related_task",
        "recorded_by",
    ).prefetch_related("workers__user")
    if user.role == User.Role.FARMER:
        return records
    if user.role == User.Role.SUPERVISOR:
        return records.filter(plot__in=visible_plots_for(user))
    return records.none()
