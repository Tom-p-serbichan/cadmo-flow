from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, Q

from accounts.models import User
from attendance.models import Attendance
from drying.access import visible_drying_records_for
from drying.models import DryingStatus
from finance.forms import FinancialRangeForm
from finance.models import CardamomSale
from finance.reporting import (
    financial_dashboard_context,
    transaction_rows,
)
from harvest.access import visible_harvests_for
from plantation.access import (
    visible_activities_for,
    visible_fertilizer_for,
    visible_plots_for,
)
from tasks.access import visible_tasks_for
from tasks.models import TaskAssignment
from workers.models import Worker


def _monthly_labels(date_from, date_to):
    month = date_from.replace(day=1)
    last_month = date_to.replace(day=1)
    labels = []
    while month <= last_month:
        labels.append(month.strftime("%Y-%m"))
        month = (
            month.replace(year=month.year + 1, month=1)
            if month.month == 12
            else month.replace(month=month.month + 1)
        )
    return labels


def _month_chart(labels, series, unit):
    return {
        "labels": labels,
        "datasets": [
            {
                "label": f"{name} ({unit})",
                "data": [float(values.get(label, 0)) for label in labels],
            }
            for name, values in series.items()
        ],
    }


def _table(columns, rows):
    return {"columns": columns, "rows": rows}


def build_report(user, report_name, date_from, date_to):
    visible_plots = visible_plots_for(user)
    harvests = visible_harvests_for(user).filter(
        harvest_date__range=(date_from, date_to)
    )
    drying_records = visible_drying_records_for(user).filter(
        harvest_record__harvest_date__range=(date_from, date_to)
    )
    labels = _monthly_labels(date_from, date_to)
    data = {
        "title": dict(
            (
                ("overview", "Reports overview"),
                ("harvest", "Harvest report"),
                ("drying", "Drying report"),
                ("workers", "Workforce report"),
                ("plantation", "Plantation report"),
                ("stock_sales", "Dried stock & sales report"),
                ("finance", "Financial report"),
            )
        )[report_name],
        "summary": [],
        "table": _table([], []),
        "chart_data": {"labels": [], "datasets": []},
        "chart_title": "",
        "chart_unit": "",
        "date_from": date_from,
        "date_to": date_to,
        "report_name": report_name,
    }

    if report_name in ("overview", "harvest"):
        records = list(
            harvests.select_related("plot", "recorded_by", "supervisor")
        )
        totals = defaultdict(Decimal)
        monthly = defaultdict(lambda: defaultdict(Decimal))
        for record in records:
            totals[record.quantity_unit] += record.quantity
            monthly[record.quantity_unit][record.harvest_date.strftime("%Y-%m")] += record.quantity
        data["summary"] = [
            {"label": f"Harvest ({unit})", "value": f"{amount:,.3f}"}
            for unit, amount in sorted(totals.items())
        ] + [
            {"label": "Harvest records", "value": len(records)},
            {
                "label": "Plots harvested",
                "value": len({record.plot_id for record in records}),
            },
        ]
        data["table"] = _table(
            ["Harvest ID", "Date", "Plot", "Quantity", "Unit", "Grade", "Recorded by"],
            [
                [
                    record.harvest_code,
                    record.harvest_date,
                    record.plot.name,
                    record.quantity,
                    record.get_quantity_unit_display(),
                    record.quality_grade,
                    record.recorded_by.get_full_name() or record.recorded_by.username,
                ]
                for record in records
            ],
        )
        data["chart_title"] = "Monthly harvest by recorded unit"
        data["chart_unit"] = "quantity is separated by unit"
        data["chart_data"] = _month_chart(
            labels,
            {
                dict(type(record).QuantityUnit.choices).get(unit, unit): values
                for unit, values in monthly.items()
            },
            "recorded quantity",
        )
        if report_name == "overview":
            data["summary"] += [
                {
                    "label": "Active plots",
                    "value": visible_plots.filter(is_active=True).count(),
                },
                {"label": "Work tasks", "value": visible_tasks_for(user).count()},
            ]

    if report_name in ("overview", "drying"):
        records = list(drying_records.select_related("harvest_record__plot"))
        fresh_kg = Decimal("0")
        dried_kg = Decimal("0")
        monthly_fresh = defaultdict(Decimal)
        monthly_dried = defaultdict(Decimal)
        rows = []
        for record in records:
            fresh_amount = record.fresh_quantity_grams / Decimal("1000")
            fresh_kg += fresh_amount
            month = record.harvest_record.harvest_date.strftime("%Y-%m")
            monthly_fresh[month] += fresh_amount
            output_kg = Decimal("0")
            if record.status == DryingStatus.COMPLETED:
                output_kg = record.dried_quantity_grams / Decimal("1000")
                dried_kg += output_kg
                monthly_dried[month] += output_kg
            rows.append(
                [
                    record.drying_code,
                    record.harvest_record.harvest_date,
                    record.harvest_record.plot.name,
                    record.fresh_quantity,
                    record.get_fresh_quantity_unit_display(),
                    record.dried_quantity if record.status == DryingStatus.COMPLETED else "",
                    record.get_dried_quantity_unit_display() if record.status == DryingStatus.COMPLETED else "",
                    record.get_status_display(),
                    record.yield_percentage if record.status == DryingStatus.COMPLETED else "",
                ]
            )
        if report_name == "drying":
            data["summary"] = [
                {"label": "Fresh input (kg)", "value": f"{fresh_kg:,.3f}"},
                {"label": "Completed dried output (kg)", "value": f"{dried_kg:,.3f}"},
                {"label": "Drying batches", "value": len(records)},
            ]
            data["table"] = _table(
                ["Batch ID", "Harvest date", "Plot", "Fresh input", "Input unit", "Dried output", "Output unit", "Status", "Yield (%)"],
                rows,
            )
            data["chart_title"] = "Monthly drying input and completed output"
            data["chart_unit"] = "kilograms"
            data["chart_data"] = _month_chart(
                labels,
                {"Fresh input": monthly_fresh, "Dried output": monthly_dried},
                "kg",
            )

    if report_name in ("overview", "workers"):
        if user.role == User.Role.SUPERVISOR:
            workers = Worker.objects.filter(
                Q(assigned_supervisor=user)
                | Q(task_assignments__task__assigned_supervisor=user)
            ).distinct()
        else:
            workers = Worker.objects.all()
        attendance = Attendance.objects.filter(
            worker__in=workers,
            attendance_date__range=(date_from, date_to),
        ).select_related("worker__user")
        attendance_counts = defaultdict(lambda: defaultdict(int))
        for record in attendance:
            attendance_counts[record.worker_id][record.status] += 1
        task_counts = defaultdict(int)
        for row in TaskAssignment.objects.filter(
            task__in=visible_tasks_for(user),
            task__start_date__range=(date_from, date_to),
            worker__in=workers,
        ).values("worker_id").annotate(total=Count("pk")):
            task_counts[row["worker_id"]] = row["total"]
        rows = [
            [
                worker.worker_id,
                worker.user.get_full_name() or worker.user.username,
                worker.get_employment_status_display(),
                attendance_counts[worker.pk][Attendance.Status.PRESENT],
                attendance_counts[worker.pk][Attendance.Status.HALF_DAY],
                attendance_counts[worker.pk][Attendance.Status.ABSENT],
                task_counts[worker.pk],
            ]
            for worker in workers.select_related("user")
        ]
        if report_name == "workers":
            data["summary"] = [
                {"label": "Workers in scope", "value": workers.count()},
                {"label": "Attendance records", "value": sum(sum(counts.values()) for counts in attendance_counts.values())},
                {"label": "Assigned task links", "value": sum(task_counts.values())},
            ]
            data["table"] = _table(
                ["Worker ID", "Worker", "Employment", "Present", "Half day", "Absent", "Tasks started in period"],
                rows,
            )
            data["chart_title"] = "Attendance records by status"
            data["chart_unit"] = "records"
            data["chart_data"] = {
                "labels": ["Present", "Half day", "Absent"],
                "datasets": [
                    {
                        "label": "Attendance records",
                        "data": [
                            sum(counts[Attendance.Status.PRESENT] for counts in attendance_counts.values()),
                            sum(counts[Attendance.Status.HALF_DAY] for counts in attendance_counts.values()),
                            sum(counts[Attendance.Status.ABSENT] for counts in attendance_counts.values()),
                        ],
                    }
                ],
            }
        elif report_name == "overview":
            data["summary"].append({"label": "Workers in scope", "value": workers.count()})

    if report_name in ("overview", "plantation"):
        plots = list(visible_plots.order_by("name"))
        activity_counts = defaultdict(int)
        fertilizer_counts = defaultdict(int)
        for item in visible_activities_for(user).filter(
            activity_date__range=(date_from, date_to)
        ).values("plot_id").annotate(total=Count("pk")):
            activity_counts[item["plot_id"]] = item["total"]
        for item in visible_fertilizer_for(user).filter(
            application_date__range=(date_from, date_to)
        ).values("plot_id").annotate(total=Count("pk")):
            fertilizer_counts[item["plot_id"]] = item["total"]
        if report_name == "plantation":
            data["summary"] = [
                {"label": "Plots", "value": len(plots)},
                {"label": "Active plots", "value": sum(plot.is_active for plot in plots)},
                {"label": "Total area (acres)", "value": f"{sum((plot.area_acres for plot in plots), Decimal('0')):,.2f}"},
                {"label": "Recorded plants", "value": f"{sum(plot.plant_count or 0 for plot in plots):,}"},
            ]
            data["table"] = _table(
                ["Plot ID", "Plot", "Status", "Area (acres)", "Plants", "Fertilizer applications", "Maintenance activities"],
                [
                    [plot.plot_code, plot.name, "Active" if plot.is_active else "Inactive", plot.area_acres, plot.plant_count or 0, fertilizer_counts[plot.pk], activity_counts[plot.pk]]
                    for plot in plots
                ],
            )
            data["chart_title"] = "Plot area"
            data["chart_unit"] = "acres"
            data["chart_data"] = {
                "labels": [plot.name for plot in plots],
                "datasets": [{"label": "Area (acres)", "data": [float(plot.area_acres) for plot in plots]}],
            }
        elif report_name == "overview":
            data["summary"] += [
                {"label": "Total area (acres)", "value": f"{sum((plot.area_acres for plot in plots), Decimal('0')):,.2f}"},
                {"label": "Recorded plants", "value": f"{sum(plot.plant_count or 0 for plot in plots):,}"},
            ]

    if report_name == "stock_sales" or (
        report_name == "overview" and user.role == User.Role.FARMER
    ):
        completed_batches = (
            visible_drying_records_for(user)
            .filter(status=DryingStatus.COMPLETED)
        )
        batches = list(
            completed_batches.prefetch_related("sales").select_related(
                "harvest_record__plot"
            )
        )
        sold_grams = Decimal("0")
        available_grams = Decimal("0")
        for batch in batches:
            sold_grams += batch.quantity_sold_grams
            available_grams += batch.available_quantity_grams
        sales = CardamomSale.objects.filter(
            drying_record__in=completed_batches,
            sale_date__range=(date_from, date_to),
        ).select_related("drying_record__harvest_record__plot")
        sale_rows = list(sales)
        sale_months = defaultdict(Decimal)
        for sale in sale_rows:
            sale_months[sale.sale_date.strftime("%Y-%m")] += (
                sale.quantity_sold_grams / Decimal("1000")
            )
        if report_name == "stock_sales":
            data["summary"] = [
                {"label": "Dried stock available (kg)", "value": f"{available_grams / Decimal('1000'):,.3f}"},
                {"label": "Stock sold in period (kg)", "value": f"{sum((sale.quantity_sold_grams for sale in sale_rows), Decimal('0')) / Decimal('1000'):,.3f}"},
                {"label": "Sales in period", "value": len(sale_rows)},
                {"label": "Completed batches in scope", "value": len(batches)},
            ]
            data["table"] = _table(
                ["Sale ID", "Sale date", "Plot", "Buyer", "Quantity", "Unit", "Sale value (₹)", "Received (₹)", "Balance (₹)"],
                [
                    [sale.sale_code, sale.sale_date, sale.drying_record.harvest_record.plot.name, sale.buyer_name, sale.quantity_sold, sale.get_quantity_unit_display(), sale.total_amount, sale.amount_received, sale.balance_due]
                    for sale in sale_rows
                ],
            )
            data["chart_title"] = "Monthly dried cardamom sold"
            data["chart_unit"] = "kilograms"
            data["chart_data"] = _month_chart(labels, {"Sales": sale_months}, "kg")
        elif report_name == "overview":
            data["summary"].append(
                {"label": "Available dried stock (kg)", "value": f"{available_grams / Decimal('1000'):,.3f}"}
            )

    if report_name in ("overview", "finance") and user.role == User.Role.FARMER:
        finance_form = FinancialRangeForm(
            {
                "period": "custom",
                "date_from": date_from.isoformat(),
                "date_to": date_to.isoformat(),
            }
        )
        financial = financial_dashboard_context(finance_form)
        rows = transaction_rows(date_from, date_to)
        if report_name == "finance":
            flow_in = sum((row["income"] for row in rows), Decimal("0.00"))
            flow_out = sum((row["expense"] for row in rows), Decimal("0.00"))
            data["summary"] = [
                {"label": "Sales revenue (₹)", "value": f"{financial['sales_revenue']:,.2f}"},
                {"label": "Expenses (₹)", "value": f"{financial['total_expenses']:,.2f}"},
                {"label": "Net profit (₹)", "value": f"{financial['net_profit']:,.2f}"},
                {"label": "Income received (₹)", "value": f"{financial['income_received']:,.2f}"},
                {"label": "Expenses paid (₹)", "value": f"{financial['total_expenses_paid']:,.2f}"},
                {"label": "Cash flow net (₹)", "value": f"{flow_in - flow_out:,.2f}"},
                {"label": "Customer payments pending (₹)", "value": f"{financial['pending_customer_payments']:,.2f}"},
                {"label": "Expense balances pending (₹)", "value": f"{financial['pending_expenses']:,.2f}"},
            ]
            data["table"] = _table(
                ["Date", "Transaction ID", "Type", "Description", "Income received (₹)", "Expense paid (₹)", "Payment method"],
                [
                    [row["date"], row["transaction_id"], row["type"], row["description"], row["income"], row["expense"], row["payment_method"]]
                    for row in rows
                ],
            )
            data["chart_title"] = "Financial dashboard"
            data["chart_unit"] = "Indian rupees (₹)"
            data["chart_data"] = financial["chart_data"]["monthly_income_expenses"]
        else:
            data["summary"] += [
                {"label": "Sales revenue (₹)", "value": f"{financial['sales_revenue']:,.2f}"},
                {"label": "Net profit (₹)", "value": f"{financial['net_profit']:,.2f}"},
            ]
        data["finance_context"] = financial

    if report_name == "overview":
        data["table"] = _table(
            ["Report area", "Records in selected period"],
            [
                ["Harvest", harvests.count()],
                ["Drying batches", drying_records.count()],
                ["Plantation plots", visible_plots.count()],
                ["Work tasks", visible_tasks_for(user).filter(start_date__range=(date_from, date_to)).count()],
            ],
        )
        data["chart_title"] = "Monthly harvest by recorded unit"
        data["chart_unit"] = "quantities are kept separate by recorded unit"

    return data
