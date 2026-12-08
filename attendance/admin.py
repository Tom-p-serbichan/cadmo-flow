from django.contrib import admin

from accounts.models import User

from .models import Attendance


@admin.register(Attendance)
class AttendanceAdmin(admin.ModelAdmin):
    list_display = (
        "worker",
        "attendance_date",
        "status",
        "created_by",
        "created_at",
    )
    list_filter = ("status", "attendance_date")
    search_fields = (
        "worker__user__username",
        "worker__user__first_name",
        "worker__user__last_name",
    )
    autocomplete_fields = ("worker", "created_by")
    readonly_fields = ("created_at", "updated_at")

    def _can_manage_attendance(self, request):
        return request.user.is_superuser or request.user.role == User.Role.FARMER

    def has_module_permission(self, request):
        return self._can_manage_attendance(request)

    def has_view_permission(self, request, obj=None):
        return self._can_manage_attendance(request)

    def has_add_permission(self, request):
        return self._can_manage_attendance(request)

    def has_change_permission(self, request, obj=None):
        return self._can_manage_attendance(request)

    def has_delete_permission(self, request, obj=None):
        return self._can_manage_attendance(request)
