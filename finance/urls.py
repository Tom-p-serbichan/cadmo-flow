from django.urls import path

from . import views

app_name = "finance"

urlpatterns = [
    path("", views.financial_dashboard, name="dashboard"),
    path("salary/", views.salary_dashboard, name="salary_dashboard"),
    path("monthly/", views.monthly_salary, name="monthly_salary"),
    path("my-salary/", views.worker_salary, name="worker_salary"),
    path(
        "statements/<int:statement_id>/",
        views.salary_statement_detail,
        name="salary_statement",
    ),
    path(
        "statements/<int:statement_id>/payments/add/",
        views.record_payment,
        name="record_payment",
    ),
    path("sales/", views.cardamom_sales, name="sales"),
    path("sales/add/", views.cardamom_sale_create, name="sale_create"),
    path(
        "sales/<int:sale_id>/",
        views.cardamom_sale_detail,
        name="sale_detail",
    ),
    path(
        "sales/<int:sale_id>/edit/",
        views.cardamom_sale_update,
        name="sale_update",
    ),
    path(
        "sales/<int:sale_id>/delete/",
        views.cardamom_sale_delete,
        name="sale_delete",
    ),
    path("expenses/", views.manual_expenses, name="expenses"),
    path("expenses/add/", views.manual_expense_create, name="expense_create"),
    path(
        "expenses/<int:expense_id>/",
        views.manual_expense_detail,
        name="expense_detail",
    ),
    path(
        "expenses/<int:expense_id>/edit/",
        views.manual_expense_update,
        name="expense_update",
    ),
    path(
        "expenses/<int:expense_id>/delete/",
        views.manual_expense_delete,
        name="expense_delete",
    ),
    path(
        "expenses/<int:expense_id>/receipt/",
        views.manual_expense_receipt,
        name="expense_receipt",
    ),
    path("transactions/", views.transaction_history, name="transactions"),
    path("reports/", views.financial_reports, name="reports"),
]
