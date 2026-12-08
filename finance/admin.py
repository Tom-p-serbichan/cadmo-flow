from django.contrib import admin

from accounts.models import User

from .models import CardamomSale, ManualExpense, Payment, SalaryStatement


class FarmerFinanceAdmin(admin.ModelAdmin):
    def _can_view_finance(self, request):
        return request.user.role == User.Role.FARMER

    def has_module_permission(self, request):
        return self._can_view_finance(request)

    def has_view_permission(self, request, obj=None):
        return self._can_view_finance(request)


@admin.register(SalaryStatement)
class SalaryStatementAdmin(FarmerFinanceAdmin):
    list_display = (
        "worker",
        "salary_month",
        "present_days",
        "half_days",
        "payable_amount",
    )
    list_filter = ("salary_month",)
    search_fields = (
        "worker__user__username",
        "worker__user__first_name",
        "worker__user__last_name",
    )
    readonly_fields = (
        "worker",
        "salary_month",
        "daily_wage",
        "present_days",
        "half_days",
        "absent_days",
        "additional_payments",
        "deductions",
        "advances",
        "created_by",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Payment)
class PaymentAdmin(FarmerFinanceAdmin):
    list_display = (
        "salary_statement",
        "amount",
        "payment_date",
        "method",
        "recorded_by",
    )
    list_filter = ("method", "payment_date")
    search_fields = (
        "salary_statement__worker__user__username",
        "salary_statement__worker__user__first_name",
        "salary_statement__worker__user__last_name",
        "reference",
    )
    readonly_fields = (
        "salary_statement",
        "amount",
        "payment_date",
        "method",
        "reference",
        "recorded_by",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(CardamomSale)
class CardamomSaleAdmin(FarmerFinanceAdmin):
    list_display = (
        "sale_code",
        "sale_date",
        "buyer_name",
        "drying_record",
        "quantity_sold",
        "quantity_unit",
        "total_amount",
        "amount_received",
    )
    list_filter = ("sale_date", "quantity_unit")
    search_fields = (
        "buyer_name",
        "reference",
        "drying_record__harvest_record__plot__name",
    )
    readonly_fields = (
        "drying_record",
        "sale_date",
        "buyer_name",
        "quantity_sold",
        "quantity_unit",
        "price_per_kg",
        "amount_received",
        "reference",
        "recorded_by",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ManualExpense)
class ManualExpenseAdmin(FarmerFinanceAdmin):
    list_display = (
        "expense_code",
        "expense_date",
        "category",
        "title",
        "amount",
        "amount_paid",
        "plot",
        "created_by",
    )
    list_filter = ("category", "expense_date", "payment_method")
    search_fields = ("title", "vendor_name", "plot__name")
    readonly_fields = (
        "expense_date",
        "category",
        "title",
        "description",
        "amount",
        "amount_paid",
        "payment_method",
        "vendor_name",
        "plot",
        "receipt",
        "remarks",
        "created_by",
        "updated_by",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
