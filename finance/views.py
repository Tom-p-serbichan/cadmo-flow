import mimetypes
from datetime import date
from decimal import Decimal
from pathlib import Path

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import (
    Count,
    DecimalField,
    ExpressionWrapper,
    F,
    OuterRef,
    Q,
    Subquery,
    Sum,
    Value,
)
from django.db.models.functions import Coalesce, Round
from django.forms import formset_factory
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from attendance.models import Attendance
from drying.services import lock_drying_stock
from workers.models import Worker

from .forms import (
    CardamomSaleFilterForm,
    CardamomSaleForm,
    FinancialRangeForm,
    ManualExpenseFilterForm,
    ManualExpenseForm,
    PaymentForm,
    SalaryAdjustmentForm,
    SalaryMonthForm,
    TransactionFilterForm,
)
from .models import (
    CardamomSale,
    ManualExpense,
    MONEY_ZERO,
    Payment,
    SalaryStatement,
    money,
)
from .reporting import financial_dashboard_context, transaction_rows


def _access_denied(request):
    return render(request, "errors/403.html", status=403)


def _financial_form(request):
    data = request.GET if request.GET else {"period": "this_month"}
    return FinancialRangeForm(data)


@login_required
def financial_dashboard(request):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)
    context = financial_dashboard_context(_financial_form(request))
    return render(request, "finance/dashboard.html", context)


@login_required
def financial_reports(request):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)
    context = financial_dashboard_context(_financial_form(request))
    return render(request, "finance/reports.html", context)


@login_required
def transaction_history(request):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)
    form = TransactionFilterForm(request.GET or {})
    if form.is_valid():
        cleaned = form.cleaned_data
        date_from = cleaned["date_from"] or date.min
        date_to = cleaned["date_to"] or timezone.localdate()
        rows = transaction_rows(
            date_from,
            date_to,
            cleaned["transaction_type"],
        )
    else:
        rows = []
    page_obj = Paginator(rows, 25).get_page(request.GET.get("page"))
    return render(
        request,
        "finance/transactions.html",
        {"form": form, "page_obj": page_obj},
    )

def _active_workers():
    return Worker.objects.filter(
        employment_status=Worker.EmploymentStatus.ACTIVE,
        user__is_active=True,
    ).select_related("user")


def _attendance_counts(workers, salary_month):
    month_end = (
        salary_month.replace(year=salary_month.year + 1, month=1)
        if salary_month.month == 12
        else salary_month.replace(month=salary_month.month + 1)
    )
    counts = (
        Attendance.objects.filter(
            worker__in=workers,
            attendance_date__gte=salary_month,
            attendance_date__lt=month_end,
        )
        .values("worker_id")
        .annotate(
            present=Count("pk", filter=Q(status=Attendance.Status.PRESENT)),
            half_days=Count("pk", filter=Q(status=Attendance.Status.HALF_DAY)),
            absent=Count("pk", filter=Q(status=Attendance.Status.ABSENT)),
        )
    )
    return {
        row["worker_id"]: {
            "present_days": row["present"],
            "half_days": row["half_days"],
            "absent_days": row["absent"],
        }
        for row in counts
    }


def _earned_wage(daily_wage, attendance_counts):
    return money(
        daily_wage * attendance_counts["present_days"]
        + daily_wage * attendance_counts["half_days"] * Decimal("0.5")
    )


def _salary_metrics():
    money_field = DecimalField(max_digits=18, decimal_places=2)
    payment_totals = (
        Payment.objects.filter(salary_statement=OuterRef("pk"))
        .order_by()
        .values("salary_statement")
        .annotate(total=Sum("amount"))
        .values("total")[:1]
    )
    earned = Round(
        F("daily_wage") * F("present_days")
        + F("daily_wage") * F("half_days") * Value(Decimal("0.5")),
        precision=2,
        output_field=money_field,
    )
    payable = ExpressionWrapper(
        earned
        + F("additional_payments")
        - F("deductions")
        - F("advances"),
        output_field=money_field,
    )
    paid = Coalesce(
        Subquery(payment_totals, output_field=money_field),
        Value(MONEY_ZERO, output_field=money_field),
        output_field=money_field,
    )
    return SalaryStatement.objects.annotate(
        _payable=payable,
        _paid=paid,
        _balance=ExpressionWrapper(
            F("_payable") - F("_paid"),
            output_field=money_field,
        ),
    )


@login_required
def salary_dashboard(request):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)

    metrics = _salary_metrics()
    totals = metrics.aggregate(
        total_payable=Sum("_payable"),
        total_paid=Sum("_paid"),
        total_pending=Sum("_balance"),
    )
    recent_statements = SalaryStatement.objects.select_related(
        "worker__user"
    ).prefetch_related("payments")[:10]
    sale_records = CardamomSale.objects.select_related(
        "drying_record",
        "drying_record__harvest_record__plot",
        "recorded_by",
    )
    sales = list(sale_records)
    return render(
        request,
        "finance/salary_dashboard.html",
        {
            "total_payable": totals["total_payable"] or MONEY_ZERO,
            "total_paid": totals["total_paid"] or MONEY_ZERO,
            "total_pending": totals["total_pending"] or MONEY_ZERO,
            "workers_awaiting_payment": (
                metrics.filter(_balance__gt=MONEY_ZERO)
                .values("worker_id")
                .distinct()
                .count()
            ),
            "recent_statements": recent_statements,
            "sales_income": sum(
                (sale.total_amount for sale in sales),
                MONEY_ZERO,
            ),
            "sales_received": sum(
                (sale.amount_received for sale in sales),
                MONEY_ZERO,
            ),
            "sales_outstanding": sum(
                (sale.balance_due for sale in sales),
                MONEY_ZERO,
            ),
            "recent_sales": sales[:8],
        },
    )


@login_required
def cardamom_sale_detail(request, sale_id):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)
    sale = get_object_or_404(
        CardamomSale.objects.select_related(
            "drying_record__harvest_record__plot",
            "drying_record__harvest_record",
            "recorded_by",
        ),
        pk=sale_id,
    )
    return render(request, "finance/sale_detail.html", {"sale": sale})


@login_required
def cardamom_sales(request):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)
    filters = CardamomSaleFilterForm(request.GET or None, user=request.user)
    sales = CardamomSale.objects.select_related(
        "drying_record__harvest_record__plot",
        "recorded_by",
    )
    if filters.is_valid():
        cleaned = filters.cleaned_data
        search = cleaned["search"].strip()
        if search:
            query = (
                Q(buyer_name__icontains=search)
                | Q(reference__icontains=search)
                | Q(drying_record__machine_identifier__icontains=search)
                | Q(drying_record__harvest_record__plot__name__icontains=search)
            )
            code = search.upper()
            if code.startswith("SALE-"):
                code = code[5:]
            elif code.startswith("SAL-"):
                code = code[4:]
            if code.startswith("DRY-"):
                code = code[4:]
            if code.startswith("HRV-"):
                code = code[4:]
            if code.isdigit():
                query |= (
                    Q(pk=int(code))
                    | Q(drying_record_id=int(code))
                    | Q(drying_record__harvest_record_id=int(code))
                )
            sales = sales.filter(query)
        if cleaned["date_from"]:
            sales = sales.filter(sale_date__gte=cleaned["date_from"])
        if cleaned["date_to"]:
            sales = sales.filter(sale_date__lte=cleaned["date_to"])
        if cleaned["plot"]:
            sales = sales.filter(
                drying_record__harvest_record__plot=cleaned["plot"]
            )
        status = cleaned["payment_status"]
        if status:
            matching_ids = [
                sale.pk
                for sale in sales
                if (
                    sale.payment_status_key == status
                )
            ]
            sales = sales.filter(pk__in=matching_ids)
    elif request.GET:
        sales = sales.none()

    page_obj = Paginator(sales, 20).get_page(request.GET.get("page"))
    return render(
        request,
        "finance/sales_list.html",
        {"filters": filters, "page_obj": page_obj},
    )


@login_required
def cardamom_sale_create(request):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)
    if request.method == "POST":
        form = CardamomSaleForm(request.POST)
        if form.is_valid():
            record_id = form.cleaned_data["drying_record"].pk
            with transaction.atomic():
                locked = lock_drying_stock([record_id]).get(record_id)
                if locked is None:
                    form.add_error(
                        "drying_record",
                        "The selected drying stock is no longer available.",
                    )
                else:
                    form = CardamomSaleForm(request.POST)
                    if form.is_valid():
                        sale = form.save(commit=False)
                        sale.recorded_by = request.user
                        sale.full_clean()
                        sale.save()
                        messages.success(request, "Cardamom sale recorded.")
                        return redirect("finance:sales")
    else:
        form = CardamomSaleForm(
            initial={"sale_date": timezone.localdate()}
        )
    return render(
        request,
        "finance/sale_form.html",
        {
            "form": form,
            "is_create": True,
            "drying_details": form.drying_details,
        },
    )


@login_required
def cardamom_sale_update(request, sale_id):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)
    sale = get_object_or_404(
        CardamomSale.objects.select_related("drying_record"),
        pk=sale_id,
    )
    if request.method == "POST":
        form = CardamomSaleForm(request.POST, instance=sale)
        if form.is_valid():
            with transaction.atomic():
                locked = lock_drying_stock([sale.drying_record_id]).get(
                    sale.drying_record_id
                )
                if locked is None:
                    form.add_error(
                        "drying_record",
                        "The linked drying batch is no longer available.",
                    )
                else:
                    sale = get_object_or_404(
                        CardamomSale.objects.select_related("drying_record"),
                        pk=sale_id,
                    )
                    form = CardamomSaleForm(
                        request.POST,
                        instance=sale,
                    )
                    if form.is_valid():
                        updated = form.save(commit=False)
                        updated.full_clean()
                        updated.save()
                        messages.success(request, "Cardamom sale updated.")
                        return redirect("finance:sales")
    else:
        form = CardamomSaleForm(instance=sale)
    return render(
        request,
        "finance/sale_form.html",
        {
            "form": form,
            "is_create": False,
            "sale": sale,
            "drying_details": form.drying_details,
        },
    )


@login_required
def cardamom_sale_delete(request, sale_id):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)
    sale = get_object_or_404(
        CardamomSale.objects.select_related(
            "drying_record__harvest_record__plot"
        ),
        pk=sale_id,
    )
    if request.method == "POST":
        if request.POST.get("confirm") != "yes":
            messages.error(request, "Confirm the deletion to continue.")
            return redirect("finance:sales")
        with transaction.atomic():
            lock_drying_stock([sale.drying_record_id])
            sale.delete()
        messages.success(
            request,
            "Sale deleted and its quantity returned to available stock.",
        )
        return redirect("finance:sales")
    if request.method != "GET":
        return _access_denied(request)
    return render(
        request,
        "finance/sale_confirm_delete.html",
        {"sale": sale},
    )


@login_required
def manual_expenses(request):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)
    filters = ManualExpenseFilterForm(request.GET or None)
    expenses = ManualExpense.objects.select_related("plot", "created_by")
    if filters.is_valid():
        cleaned = filters.cleaned_data
        search = cleaned["search"].strip()
        if search:
            expenses = expenses.filter(
                Q(title__icontains=search)
                | Q(vendor_name__icontains=search)
                | Q(description__icontains=search)
            )
        if cleaned["date_from"]:
            expenses = expenses.filter(
                expense_date__gte=cleaned["date_from"]
            )
        if cleaned["date_to"]:
            expenses = expenses.filter(expense_date__lte=cleaned["date_to"])
        if cleaned["category"]:
            expenses = expenses.filter(category=cleaned["category"])
        if cleaned["plot"]:
            expenses = expenses.filter(plot=cleaned["plot"])
        if cleaned["payment_status"]:
            expense_ids = [
                expense.pk
                for expense in expenses
                if expense.payment_status == cleaned["payment_status"]
            ]
            expenses = expenses.filter(pk__in=expense_ids)
    elif request.GET:
        expenses = expenses.none()
    page_obj = Paginator(expenses, 20).get_page(request.GET.get("page"))
    return render(
        request,
        "finance/expenses_list.html",
        {"filters": filters, "page_obj": page_obj},
    )


@login_required
def manual_expense_create(request):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)
    if request.method == "POST":
        form = ManualExpenseForm(request.POST, request.FILES)
        if form.is_valid():
            expense = form.save(commit=False)
            expense.created_by = request.user
            expense.updated_by = request.user
            expense.full_clean()
            expense.save()
            messages.success(
                request,
                f"{expense.expense_code} was recorded.",
            )
            return redirect("finance:expense_detail", expense_id=expense.pk)
    else:
        form = ManualExpenseForm(
            initial={"expense_date": timezone.localdate()}
        )
    return render(
        request,
        "finance/expense_form.html",
        {"form": form, "is_create": True},
    )


@login_required
def manual_expense_detail(request, expense_id):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)
    expense = get_object_or_404(
        ManualExpense.objects.select_related("plot", "created_by", "updated_by"),
        pk=expense_id,
    )
    return render(
        request,
        "finance/expense_detail.html",
        {"expense": expense},
    )


@login_required
def manual_expense_update(request, expense_id):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)
    expense = get_object_or_404(ManualExpense, pk=expense_id)
    old_receipt = expense.receipt
    if request.method == "POST":
        form = ManualExpenseForm(
            request.POST,
            request.FILES,
            instance=expense,
        )
        if form.is_valid():
            updated = form.save(commit=False)
            updated.updated_by = request.user
            updated.full_clean()
            updated.save()
            form.save_m2m()
            if old_receipt and old_receipt.name != updated.receipt.name:
                transaction.on_commit(
                    lambda: old_receipt.storage.delete(old_receipt.name)
                )
            messages.success(
                request,
                f"{updated.expense_code} was updated.",
            )
            return redirect("finance:expense_detail", expense_id=updated.pk)
    else:
        form = ManualExpenseForm(instance=expense)
    return render(
        request,
        "finance/expense_form.html",
        {"form": form, "is_create": False, "expense": expense},
    )


@login_required
def manual_expense_delete(request, expense_id):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)
    expense = get_object_or_404(ManualExpense, pk=expense_id)
    if request.method == "POST":
        if request.POST.get("confirm") != "yes":
            messages.error(request, "Confirm the deletion to continue.")
            return redirect("finance:expense_detail", expense_id=expense.pk)
        receipt = expense.receipt
        expense.delete()
        if receipt:
            transaction.on_commit(
                lambda: receipt.storage.delete(receipt.name)
            )
        messages.success(
            request,
            f"{expense.expense_code} was deleted.",
        )
        return redirect("finance:expenses")
    if request.method != "GET":
        return _access_denied(request)
    return render(
        request,
        "finance/expense_confirm_delete.html",
        {"expense": expense},
    )


@login_required
def manual_expense_receipt(request, expense_id):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)
    expense = get_object_or_404(ManualExpense, pk=expense_id)
    if not expense.receipt:
        return render(request, "errors/404.html", status=404)
    content_type = (
        mimetypes.guess_type(expense.receipt.name)[0]
        or "application/octet-stream"
    )
    return FileResponse(
        expense.receipt.open("rb"),
        as_attachment=True,
        filename=Path(expense.receipt.name).name,
        content_type=content_type,
    )


@login_required
def monthly_salary(request):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)

    month_form = SalaryMonthForm(request.POST if request.method == "POST" else request.GET or None)
    if request.method == "GET" and not request.GET:
        salary_month = timezone.localdate().replace(day=1)
    elif month_form.is_valid():
        salary_month = month_form.cleaned_data["month"]
    else:
        salary_month = timezone.localdate().replace(day=1)

    workers = list(_active_workers().order_by(
        "user__first_name",
        "user__last_name",
        "user__username",
        "pk",
    ))
    counts_by_worker = _attendance_counts(workers, salary_month)
    statement_map = {
        statement.worker_id: statement
        for statement in SalaryStatement.objects.filter(
            worker__in=workers,
            salary_month=salary_month,
        ).select_related("worker__user").prefetch_related("payments")
    }
    initial = [
        {
            "worker_id": worker.pk,
            "additional_payments": statement_map[worker.pk].additional_payments
            if worker.pk in statement_map
            else MONEY_ZERO,
            "deductions": statement_map[worker.pk].deductions
            if worker.pk in statement_map
            else MONEY_ZERO,
            "advances": statement_map[worker.pk].advances
            if worker.pk in statement_map
            else MONEY_ZERO,
        }
        for worker in workers
    ]
    AdjustmentFormSet = formset_factory(SalaryAdjustmentForm, extra=0)
    formset = AdjustmentFormSet(
        request.POST if request.method == "POST" else None,
        initial=initial,
        prefix="salary",
    )
    submission_error = None

    if request.method == "POST":
        date_valid = month_form.is_valid()
        formset_valid = formset.is_valid()
        if date_valid and formset_valid:
            expected_ids = {worker.pk for worker in workers}
            submitted_ids = [
                form.cleaned_data["worker_id"] for form in formset.forms
            ]
            if (
                len(submitted_ids) != len(expected_ids)
                or set(submitted_ids) != expected_ids
            ):
                submission_error = (
                    "The worker list changed or contains invalid entries. "
                    "Reload the page and try again."
                )
            elif not workers:
                submission_error = "There are no active workers to calculate salaries for."
            else:
                forms_by_worker = {
                    form.cleaned_data["worker_id"]: form for form in formset.forms
                }
                for worker in workers:
                    if worker.pk in statement_map:
                        continue
                    form = forms_by_worker[worker.pk]
                    data = form.cleaned_data
                    adjustments = {
                        "additional_payments": data["additional_payments"] or MONEY_ZERO,
                        "deductions": data["deductions"] or MONEY_ZERO,
                        "advances": data["advances"] or MONEY_ZERO,
                    }
                    earned = _earned_wage(
                        worker.daily_wage,
                        counts_by_worker.get(
                            worker.pk,
                            {"present_days": 0, "half_days": 0, "absent_days": 0},
                        ),
                    )
                    payable = money(
                        earned
                        + adjustments["additional_payments"]
                        - adjustments["deductions"]
                        - adjustments["advances"]
                    )
                    if payable < MONEY_ZERO:
                        form.add_error(
                            None,
                            "Deductions and advances cannot exceed earned wages and additional payments.",
                        )

                if not formset.is_valid():
                    submission_error = "Correct the salary adjustments and try again."
                else:
                    created_count = 0
                    existing_count = 0
                    with transaction.atomic():
                        for worker in workers:
                            if worker.pk in statement_map:
                                existing_count += 1
                                continue
                            form = forms_by_worker[worker.pk]
                            data = form.cleaned_data
                            counts = counts_by_worker.get(
                                worker.pk,
                                {
                                    "present_days": 0,
                                    "half_days": 0,
                                    "absent_days": 0,
                                },
                            )
                            defaults = {
                                "daily_wage": worker.daily_wage,
                                **counts,
                                "additional_payments": data["additional_payments"]
                                or MONEY_ZERO,
                                "deductions": data["deductions"] or MONEY_ZERO,
                                "advances": data["advances"] or MONEY_ZERO,
                                "created_by": request.user,
                            }
                            statement = SalaryStatement(
                                worker=worker,
                                salary_month=salary_month,
                                **defaults,
                            )
                            statement.full_clean(
                                validate_unique=False,
                                validate_constraints=False,
                            )
                            _, created = SalaryStatement.objects.get_or_create(
                                worker=worker,
                                salary_month=salary_month,
                                defaults=defaults,
                            )
                            if created:
                                created_count += 1
                            else:
                                existing_count += 1

                    messages.success(
                        request,
                        f"Generated {created_count} salary statement(s). "
                        f"{existing_count} existing statement(s) were left unchanged.",
                    )
                    return redirect(
                        f"{reverse('finance:monthly_salary')}?month={salary_month:%Y-%m}"
                    )

        if submission_error:
            messages.error(request, submission_error)
        elif not month_form.is_valid():
            messages.error(request, "Select a valid salary month.")
        else:
            messages.error(request, "Correct the salary inputs and try again.")

    salary_rows = []
    forms_by_index = list(formset.forms)
    for index, worker in enumerate(workers):
        counts = counts_by_worker.get(
            worker.pk,
            {"present_days": 0, "half_days": 0, "absent_days": 0},
        )
        statement = statement_map.get(worker.pk)
        earned = statement.earned_wage if statement else _earned_wage(
            worker.daily_wage,
            counts,
        )
        form = forms_by_index[index]
        data = getattr(form, "cleaned_data", {})
        additional = data.get("additional_payments") or MONEY_ZERO
        deductions = data.get("deductions") or MONEY_ZERO
        advances = data.get("advances") or MONEY_ZERO
        projected = money(earned + additional - deductions - advances)
        salary_rows.append(
            {
                "worker": worker,
                "counts": counts,
                "statement": statement,
                "form": form,
                "earned_wage": earned,
                "projected_payable": statement.payable_amount
                if statement
                else projected,
            }
        )

    return render(
        request,
        "finance/monthly_salary.html",
        {
            "month_form": month_form,
            "salary_month": salary_month,
            "formset": formset,
            "salary_rows": salary_rows,
            "submission_error": submission_error,
        },
    )


@login_required
def salary_statement_detail(request, statement_id):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)

    statement = get_object_or_404(
        SalaryStatement.objects.select_related(
            "worker__user",
            "created_by",
        ).prefetch_related(
            "payments__recorded_by"
        ),
        pk=statement_id,
    )
    return render(
        request,
        "finance/salary_statement.html",
        {
            "statement": statement,
            "can_record_payment": request.user.role == User.Role.FARMER,
        },
    )


@login_required
def worker_salary(request):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)
    return redirect("finance:salary_dashboard")


@login_required
def record_payment(request, statement_id):
    if request.user.role != User.Role.FARMER:
        return _access_denied(request)

    statement = get_object_or_404(
        SalaryStatement.objects.select_related("worker__user"),
        pk=statement_id,
    )
    if request.method == "POST":
        form = PaymentForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                locked_statement = get_object_or_404(
                    SalaryStatement.objects.select_for_update().prefetch_related(
                        "payments"
                    ),
                    pk=statement.pk,
                )
                amount = form.cleaned_data["amount"]
                balance = locked_statement.remaining_balance
                if amount <= MONEY_ZERO:
                    form.add_error("amount", "Payment amount must be greater than zero.")
                elif balance <= MONEY_ZERO:
                    form.add_error(
                        "amount",
                        "This salary statement has no outstanding balance.",
                    )
                elif amount > balance:
                    form.add_error(
                        "amount",
                        f"Payment cannot exceed the outstanding balance of {balance:.2f}.",
                    )
                else:
                    payment = form.save(commit=False)
                    payment.salary_statement = locked_statement
                    payment.recorded_by = request.user
                    payment.full_clean()
                    payment.save()
                    messages.success(request, "Salary payment recorded.")
                    return redirect(
                        "finance:salary_statement",
                        statement_id=locked_statement.pk,
                    )
    else:
        form = PaymentForm(
            initial={"payment_date": timezone.localdate()}
        )

    return render(
        request,
        "finance/record_payment.html",
        {"statement": statement, "form": form},
    )
