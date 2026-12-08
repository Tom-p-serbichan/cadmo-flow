from django.contrib import admin

from .models import HarvestRecord


@admin.register(HarvestRecord)
class HarvestRecordAdmin(admin.ModelAdmin):
    list_display = (
        "harvest_code",
        "harvest_date",
        "plot",
        "quantity",
        "quantity_unit",
        "quality_grade",
        "recorded_by",
    )
    list_filter = ("quantity_unit", "harvest_date", "plot")
    search_fields = ("plot__name", "quality_grade", "recorded_by__username")
