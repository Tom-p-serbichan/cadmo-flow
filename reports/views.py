from io import BytesIO, StringIO
from decimal import Decimal
from xml.sax.saxutils import escape

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import render

from accounts.models import User
from finance.reporting import financial_date_range

from .forms import REPORT_CHOICES, ReportFilterForm
from .reporting import build_report


EXPORT_FORMATS = {"csv", "xlsx", "pdf"}


def _denied(request):
    return render(request, "errors/403.html", status=403)


def _authorized(request, report_name):
    if request.user.role not in (User.Role.FARMER, User.Role.SUPERVISOR):
        return False
    return not (
        report_name in ("finance", "stock_sales")
        and request.user.role != User.Role.FARMER
    )


def _choices_for(user):
    if user.role == User.Role.SUPERVISOR:
        return tuple(
            (key, label)
            for key, label in REPORT_CHOICES
            if key not in ("finance", "stock_sales")
        )
    return REPORT_CHOICES


def _report_request(request):
    form = ReportFilterForm(
        request.GET
        if request.GET
        else {"period": "this_month", "report": "overview"}
    )
    if not form.is_valid():
        return form, None
    report_name = form.cleaned_data["report"]
    if not _authorized(request, report_name):
        return form, False
    date_from, date_to = financial_date_range(form)
    return form, build_report(request.user, report_name, date_from, date_to)


@login_required
def report_dashboard(request):
    report_name = request.GET.get("report", "overview")
    if not _authorized(request, report_name):
        return _denied(request)
    form, report = _report_request(request)
    if report is False:
        return _denied(request)
    return render(
        request,
        "reports/dashboard.html",
        {
            "form": form,
            "report": report,
            "report_choices": _choices_for(request.user),
            "can_export": report is not None,
        },
    )


def _safe_cell(value):
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return float(value)
    if not isinstance(value, str):
        return value
    text = str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def _export_csv(report):
    import csv

    buffer = StringIO()
    writer = csv.writer(buffer)
    writer.writerow([_safe_cell(report["title"])])
    writer.writerow(
        [
            "Date range",
            report["date_from"].isoformat(),
            "to",
            report["date_to"].isoformat(),
        ]
    )
    writer.writerow(["Summary", "Value"])
    writer.writerows(
        [[_safe_cell(item["label"]), _safe_cell(item["value"])] for item in report["summary"]]
    )
    writer.writerow(report["table"]["columns"])
    writer.writerows(
        [[_safe_cell(value) for value in row] for row in report["table"]["rows"]]
    )
    response = HttpResponse(buffer.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="cadmo-report.csv"'
    return response


def _export_xlsx(report):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Report"
    sheet.append([report["title"]])
    sheet.append(
        [
            "Date range",
            report["date_from"].isoformat(),
            "to",
            report["date_to"].isoformat(),
        ]
    )
    sheet.append(["Summary", "Value"])
    for item in report["summary"]:
        sheet.append([_safe_cell(item["label"]), _safe_cell(item["value"])])
    table_header_row = sheet.max_row + 1
    sheet.append(report["table"]["columns"])
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="1B4332", size=14)
    for cell in sheet[3]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="2D6A4F")
    for cell in sheet[table_header_row]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1B4332")
    for row in report["table"]["rows"]:
        sheet.append([_safe_cell(value) for value in row])
    sheet.freeze_panes = f"A{table_header_row + 1}"
    sheet.auto_filter.ref = (
        f"A{table_header_row}:{sheet.cell(sheet.max_row, sheet.max_column).coordinate}"
    )
    for column in sheet.columns:
        width = min(
            max(max(len(str(cell.value or "")) for cell in column) + 2, 12),
            42,
        )
        sheet.column_dimensions[column[0].column_letter].width = width
    output = BytesIO()
    workbook.save(output)
    response = HttpResponse(
        output.getvalue(),
        content_type=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        ),
    )
    response["Content-Disposition"] = 'attachment; filename="cadmo-report.xlsx"'
    return response


def _export_pdf(report):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.platypus import (
        LongTable,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        TableStyle,
    )

    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=landscape(A4),
        leftMargin=28,
        rightMargin=28,
        topMargin=30,
        bottomMargin=30,
    )
    styles = getSampleStyleSheet()
    small = ParagraphStyle(
        "ReportCell",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=7,
        leading=8,
        alignment=TA_LEFT,
        wordWrap="CJK",
    )
    header_style = ParagraphStyle(
        "ReportHeader",
        parent=small,
        fontName="Helvetica-Bold",
        textColor=colors.white,
    )
    content = [
        Paragraph(escape(report["title"]), styles["Title"]),
        Paragraph(
            f"Period: {report['date_from']:%d %b %Y} to "
            f"{report['date_to']:%d %b %Y}",
            styles["Normal"],
        ),
        Spacer(1, 12),
    ]
    if report["summary"]:
        summary_data = [
            [
                Paragraph("Summary", header_style),
                Paragraph("Value", header_style),
            ]
        ] + [
            [
                Paragraph(escape(str(_safe_cell(item["label"]))), small),
                Paragraph(escape(str(_safe_cell(item["value"]))), small),
            ]
            for item in report["summary"]
        ]
        summary_table = LongTable(summary_data, repeatRows=1, hAlign="LEFT")
        summary_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2D6A4F")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#D9E2D9")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        content.extend([summary_table, Spacer(1, 12)])
    values = [report["table"]["columns"], *report["table"]["rows"]]
    table_data = [
        [
            Paragraph(
                escape(str(_safe_cell(value))),
                header_style if row_index == 0 else small,
            )
            for value in row
        ]
        for row_index, row in enumerate(values)
    ]
    if table_data and table_data[0]:
        table = LongTable(table_data, repeatRows=1, hAlign="LEFT")
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1B4332")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#D9E2D9")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    (
                        "ROWBACKGROUNDS",
                        (0, 1),
                        (-1, -1),
                        [colors.white, colors.HexColor("#F6F8F3")],
                    ),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        content.append(table)
    else:
        content.append(
            Paragraph("No records found for this period.", styles["Normal"])
        )
    document.build(content)
    response = HttpResponse(output.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = 'attachment; filename="cadmo-report.pdf"'
    return response


@login_required
def report_export(request, export_format):
    report_name = request.GET.get("report", "overview")
    if not _authorized(request, report_name):
        return _denied(request)
    if export_format not in EXPORT_FORMATS:
        return HttpResponse("Unsupported export format.", status=404)
    form, report = _report_request(request)
    if report is False:
        return _denied(request)
    if report is None:
        return render(
            request,
            "reports/dashboard.html",
            {
                "form": form,
                "report": None,
                "report_choices": _choices_for(request.user),
                "can_export": False,
            },
            status=400,
        )
    if export_format == "csv":
        return _export_csv(report)
    if export_format == "xlsx":
        return _export_xlsx(report)
    return _export_pdf(report)
