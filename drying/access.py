from accounts.models import User
from harvest.models import HarvestRecord
from plantation.access import visible_plots_for

from .models import DryingRecord


def visible_drying_records_for(user):
    records = DryingRecord.objects.select_related(
        "harvest_record",
        "harvest_record__plot",
        "recorded_by",
        "updated_by",
    ).prefetch_related("sales")
    if user.role == User.Role.FARMER:
        return records
    if user.role == User.Role.SUPERVISOR:
        return records.filter(
            harvest_record__plot__in=visible_plots_for(user)
        )
    return records.none()


def eligible_harvests_for(user):
    harvests = HarvestRecord.objects.select_related(
        "plot",
        "recorded_by",
        "supervisor",
    ).filter(
        plot__in=visible_plots_for(user),
        quantity_unit__in=("g", "kg", "tonne"),
    )
    if user.role == User.Role.FARMER:
        return harvests
    if user.role == User.Role.SUPERVISOR:
        return harvests
    return harvests.none()
