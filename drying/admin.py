from django.contrib import admin

from accounts.models import User

from .models import DryingRecord


@admin.register(DryingRecord)
class DryingRecordAdmin(admin.ModelAdmin):
    list_display = (
        "drying_code",
        "harvest_record",
        "status",
        "fresh_quantity",
        "fresh_quantity_unit",
        "dried_quantity",
        "dried_quantity_unit",
        "recorded_by",
    )
    list_filter = ("status", "drying_method", "completed_at")
    search_fields = (
        "harvest_record__plot__name",
        "harvest_record__quality_grade",
        "machine_identifier",
    )
    readonly_fields = (
        "harvest_record",
        "fresh_quantity",
        "fresh_quantity_unit",
        "drying_method",
        "machine_identifier",
        "started_at",
        "completed_at",
        "dried_quantity",
        "dried_quantity_unit",
        "status",
        "remarks",
        "recorded_by",
        "updated_by",
        "created_at",
        "updated_at",
    )

    def _can_view_records(self, request):
        return request.user.role == User.Role.FARMER

    def has_module_permission(self, request):
        return self._can_view_records(request)

    def has_view_permission(self, request, obj=None):
        return self._can_view_records(request)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
