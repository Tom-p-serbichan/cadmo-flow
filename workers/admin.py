from django.contrib import admin

from .models import Worker


@admin.register(Worker)
class WorkerAdmin(admin.ModelAdmin):
    list_display = (
        "worker_id",
        "get_worker_name",
        "phone_number",
        "assigned_supervisor",
        "employment_status",
    )
    list_filter = ("employment_status",)
    search_fields = (
        "user__username",
        "user__first_name",
        "user__last_name",
        "phone_number",
    )
    autocomplete_fields = ("user", "assigned_supervisor")
    readonly_fields = ("created_at", "updated_at")

    @admin.display(description="Worker")
    def get_worker_name(self, obj):
        return obj.user.get_full_name() or obj.user.username

    def has_delete_permission(self, request, obj=None):
        return False
