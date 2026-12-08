from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from drying.models import DryingRecord, DryingStatus
from .models import (
    CardamomSale,
    ManualExpense,
    MONEY_ZERO,
    Payment,
    SalaryStatement,
    money,
)


def _month_start(day):
    return day.replace(day=1)


def _month_shift(day, offset):
    month_index = day.year * 12 + day.month - 1 + offset
    year, month = divmod(month_index, 12)
    return date(year, month + 1, 1)


def financial_date_range(form):
    values = form.cleaned_data
    today = timezone.localdate()
    period = values["period"]
    if period == "custom":
        return values["date_from"], values["date_to"]
    if period == "last_month":
        end = _month_start(today) - timedelta(days=1)
        return _month_start(end), end
    if period == "last_3_months":
        return _month_shift(_month_start(today), -2), today
    if period == "this_year":
        return date(today.year, 1, 1), today
    return _month_start(today), today


def _month_keys(start, end):
    current = _month_start(start)
    last = _month_start(end)
    keys = []
    while current <= last:
        keys.append(current.strftime("%Y-%m"))
        current = _month_shift(current, 1)
    return keys


def _chart_series(labels, entries):
    return [float(entries.get(label, MONEY_ZERO)) for label in labels]


def financial_dashboard_context(form):
    valid = form.is_valid()
    if valid:
        date_from, date_to = financial_date_range(form)
        sales = list(
            CardamomSale.objects.filter(
                sale_date__range=(date_from, date_to)
            ).select_related(
                "drying_record__harvest_record__plot"
            )
        )
        manual_expenses = list(
            ManualExpense.objects.filter(
                expense_date__range=(date_from, date_to)
            ).select_related("plot")
        )
        salary_statements = list(
            SalaryStatement.objects.filter(
                salary_month__range=(date_from, date_to)
            ).prefetch_related("payments")
        )
        salary_payments = list(
            Payment.objects.filter(
                payment_date__range=(date_from, date_to)
            ).select_related("salary_statement__worker__user")
        )
    else:
        date_from = None
        date_to = None
        sales = []
        manual_expenses = []
        salary_statements = []
        salary_payments = []

    sales_revenue = sum((sale.total_amount for sale in sales), MONEY_ZERO)
    customer_receipts = sum(
        (sale.amount_received for sale in sales),
        MONEY_ZERO,
    )
    pending_customer_payments = sum(
        (sale.balance_due for sale in sales),
        MONEY_ZERO,
    )
    manual_total = sum(
        (expense.amount for expense in manual_expenses),
        MONEY_ZERO,
    )
    salary_total = sum(
        (statement.payable_amount for statement in salary_statements),
        MONEY_ZERO,
    )
    total_expenses = money(manual_total + salary_total)
    manual_paid = sum(
        (expense.amount_paid for expense in manual_expenses),
        MONEY_ZERO,
    )
    salary_paid = sum((payment.amount for payment in salary_payments), MONEY_ZERO)
    total_expenses_paid = money(manual_paid + salary_paid)
    pending_manual = sum(
        (expense.outstanding_amount for expense in manual_expenses),
        MONEY_ZERO,
    )
    pending_salary = sum(
        (statement.remaining_balance for statement in salary_statements),
        MONEY_ZERO,
    )
    pending_expenses = money(pending_manual + pending_salary)

    completed_batches = (
        DryingRecord.objects.filter(status=DryingStatus.COMPLETED)
        .prefetch_related("sales")
    )
    available_stock_grams = sum(
        (batch.available_quantity_grams for batch in completed_batches),
        Decimal("0"),
    )
    available_stock_kg = (available_stock_grams / Decimal("1000")).quantize(
        Decimal("0.001")
    )

    month_labels = (
        _month_keys(date_from, date_to)
        if date_from is not None and date_to is not None
        else []
    )
    monthly_income = defaultdict(lambda: MONEY_ZERO)
    monthly_expenses = defaultdict(lambda: MONEY_ZERO)
    category_expenses = defaultdict(lambda: MONEY_ZERO)
    customer_status = defaultdict(lambda: MONEY_ZERO)
    expense_status = defaultdict(lambda: MONEY_ZERO)

    for sale in sales:
        month = sale.sale_date.strftime("%Y-%m")
        monthly_income[month] += sale.total_amount
        customer_status[sale.payment_status_key] += sale.total_amount
    for expense in manual_expenses:
        month = expense.expense_date.strftime("%Y-%m")
        monthly_expenses[month] += expense.amount
        category_expenses[expense.get_category_display()] += expense.amount
        expense_status[expense.payment_status] += expense.amount
    for statement in salary_statements:
        month = statement.salary_month.strftime("%Y-%m")
        monthly_expenses[month] += statement.payable_amount
        category_expenses["Worker salary"] += statement.payable_amount
        if statement.payable_amount > MONEY_ZERO:
            statement_status = {
                SalaryStatement.PaymentStatus.PENDING: "unpaid",
                SalaryStatement.PaymentStatus.PARTIAL: "partial",
                SalaryStatement.PaymentStatus.PAID: "paid",
            }.get(statement.payment_status)
            if statement_status:
                expense_status[statement_status] += statement.payable_amount

    monthly_profit = {
        month: monthly_income[month] - monthly_expenses[month]
        for month in month_labels
    }
    chart_data = {
        "monthly_income_expenses": {
            "labels": month_labels,
            "datasets": [
                {
                    "label": "Sales revenue (₹)",
                    "data": _chart_series(month_labels, monthly_income),
                },
                {
                    "label": "Expenses (₹)",
                    "data": _chart_series(month_labels, monthly_expenses),
                },
            ],
        },
        "monthly_profit_loss": {
            "labels": month_labels,
            "datasets": [
                {
                    "label": "Profit / loss (₹)",
                    "data": [
                        float(monthly_profit.get(month, MONEY_ZERO))
                        for month in month_labels
                    ],
                }
            ],
        },
        "expense_categories": {
            "labels": list(category_expenses),
            "datasets": [
                {
                    "label": "Expenses (₹)",
                    "data": [
                        float(value) for value in category_expenses.values()
                    ],
                }
            ],
        },
        "monthly_sales": {
            "labels": month_labels,
            "datasets": [
                {
                    "label": "Sales revenue (₹)",
                    "data": _chart_series(month_labels, monthly_income),
                }
            ],
        },
        "customer_payment_status": {
            "labels": ["Unpaid", "Partially Paid", "Fully Paid"],
            "datasets": [
                {
                    "label": "Sales value (₹)",
                    "data": [
                        float(customer_status.get("unpaid", MONEY_ZERO)),
                        float(customer_status.get("partial", MONEY_ZERO)),
                        float(customer_status.get("paid", MONEY_ZERO)),
                    ],
                }
            ],
        },
        "expense_payment_status": {
            "labels": ["Unpaid", "Partially Paid", "Fully Paid"],
            "datasets": [
                {
                    "label": "Expense obligations (₹)",
                    "data": [
                        float(expense_status.get("unpaid", MONEY_ZERO)),
                        float(expense_status.get("partial", MONEY_ZERO)),
                        float(expense_status.get("paid", MONEY_ZERO)),
                    ],
                }
            ],
        },
    }

    has_records = bool(
        sales or manual_expenses or salary_statements or salary_payments
    )
    return {
        "form": form,
        "date_from": date_from,
        "date_to": date_to,
        "sales_revenue": money(sales_revenue),
        "total_expenses": total_expenses,
        "net_profit": money(sales_revenue - total_expenses),
        "income_received": money(customer_receipts),
        "pending_customer_payments": money(pending_customer_payments),
        "total_expenses_paid": total_expenses_paid,
        "pending_expenses": pending_expenses,
        "available_stock_kg": available_stock_kg,
        "manual_expenses": manual_expenses,
        "salary_statements": salary_statements,
        "salary_payments": salary_payments,
        "has_financial_records": has_records,
        "chart_data": chart_data,
    }


def transaction_rows(date_from, date_to, transaction_type=""):
    rows = []
    include = {
        "sale": not transaction_type or transaction_type == "sale",
        "expense": not transaction_type or transaction_type == "expense",
        "salary": not transaction_type or transaction_type == "salary",
    }
    if include["sale"]:
        sales = CardamomSale.objects.filter(
            sale_date__range=(date_from, date_to),
            amount_received__gt=MONEY_ZERO,
        ).select_related("drying_record__harvest_record__plot")
        for sale in sales:
            rows.append(
                {
                    "date": sale.sale_date,
                    "transaction_id": sale.sale_code,
                    "type": "Cardamom Sale",
                    "description": (
                        f"{sale.buyer_name} · {sale.quantity_sold} "
                        f"{sale.quantity_unit}; sale value ₹{sale.total_amount:.2f}"
                    ),
                    "income": sale.amount_received,
                    "expense": MONEY_ZERO,
                    "payment_method": sale.get_payment_method_display(),
                    "url": ("finance:sale_detail", sale.pk),
                }
            )
    if include["expense"]:
        expenses = ManualExpense.objects.filter(
            expense_date__range=(date_from, date_to),
            amount_paid__gt=MONEY_ZERO,
        ).select_related("plot")
        for expense in expenses:
            rows.append(
                {
                    "date": expense.expense_date,
                    "transaction_id": expense.expense_code,
                    "type": "Plantation Expense",
                    "description": (
                        f"{expense.title} · {expense.get_category_display()}; "
                        f"obligation ₹{expense.amount:.2f}"
                    ),
                    "income": MONEY_ZERO,
                    "expense": expense.amount_paid,
                    "payment_method": expense.get_payment_method_display(),
                    "url": ("finance:expense_detail", expense.pk),
                }
            )
    if include["salary"]:
        payments = Payment.objects.filter(
            payment_date__range=(date_from, date_to)
        ).select_related("salary_statement__worker__user")
        for payment in payments:
            statement = payment.salary_statement
            rows.append(
                {
                    "date": payment.payment_date,
                    "transaction_id": f"PAY-{payment.pk:06d}",
                    "type": "Worker Salary Payment",
                    "description": (
                        f"{statement.worker.user.get_full_name() or statement.worker.user.username} · "
                        f"{statement.salary_month:%B %Y} salary"
                    ),
                    "income": MONEY_ZERO,
                    "expense": payment.amount,
                    "payment_method": payment.get_method_display(),
                    "url": ("finance:salary_statement", statement.pk),
                }
            )
    return sorted(
        rows,
        key=lambda row: (row["date"], row["transaction_id"]),
        reverse=True,
    )
