from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from drying.models import DryingRecord, DryingStatus
from finance.models import CardamomSale, ManualExpense
from harvest.models import HarvestRecord
from plantation.models import Plot
from tasks.models import WorkTask


User = get_user_model()


class ReportsAccessAndExportTests(TestCase):
    def setUp(self):
        self.farmer = User.objects.create_user(
            username="reports-farmer",
            password="Secure-test-password-2026",
            role=User.Role.FARMER,
        )
        self.supervisor = User.objects.create_user(
            username="reports-supervisor",
            password="Secure-test-password-2026",
            role=User.Role.SUPERVISOR,
        )
        self.other_supervisor = User.objects.create_user(
            username="reports-other-supervisor",
            password="Secure-test-password-2026",
            role=User.Role.SUPERVISOR,
        )
        self.worker = User.objects.create_user(
            username="reports-worker",
            password="Secure-test-password-2026",
            role=User.Role.WORKER,
        )
        self.today = timezone.localdate()
        self.plot = self.create_plot("Reports north plot")
        self.other_plot = self.create_plot("Reports south plot")
        self.task = WorkTask.objects.create(
            title="Harvest north plot",
            activity_type=WorkTask.ActivityType.HARVESTING,
            plot=self.plot,
            assigned_supervisor=self.supervisor,
            start_date=self.today,
            deadline=self.today + timedelta(days=1),
            created_by=self.farmer,
        )
        self.harvest = self.create_harvest(self.plot, "5.000", "kg")
        self.out_of_scope_harvest = self.create_harvest(
            self.other_plot,
            "8.000",
            "bag",
        )

    def create_plot(self, name):
        return Plot.objects.create(
            name=name,
            area_acres=Decimal("1.50"),
            soil_type="Loam",
            cardamom_variety="Green Gold",
            planting_year=self.today.year - 2,
            created_by=self.farmer,
        )

    def create_harvest(self, plot, quantity, unit, harvest_date=None):
        return HarvestRecord.objects.create(
            harvest_date=harvest_date or self.today,
            plot=plot,
            quantity=Decimal(quantity),
            quantity_unit=unit,
            quality_grade="Grade A",
            recorded_by=self.farmer,
        )

    def report_url(self, report="harvest"):
        return reverse("reports:dashboard") + f"?report={report}&period=this_month"

    def test_farmer_harvest_report_uses_actual_records_and_keeps_units_separate(self):
        self.client.force_login(self.farmer)

        response = self.client.get(self.report_url())

        self.assertEqual(response.status_code, 200)
        report = response.context["report"]
        self.assertEqual(
            {item["label"]: item["value"] for item in report["summary"]}[
                "Harvest (kg)"
            ],
            "5.000",
        )
        self.assertEqual(
            {item["label"]: item["value"] for item in report["summary"]}[
                "Harvest (bag)"
            ],
            "8.000",
        )
        self.assertEqual(len(report["table"]["rows"]), 2)

    def test_supervisor_reports_only_include_authorized_plots(self):
        self.client.force_login(self.supervisor)

        response = self.client.get(self.report_url())

        self.assertEqual(response.status_code, 200)
        rows = response.context["report"]["table"]["rows"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][2], self.plot.name)

    def test_workers_and_supervisors_are_denied_financial_reports(self):
        for user in (self.worker, self.supervisor):
            reports = ["finance"]
            if user == self.supervisor:
                reports.append("stock_sales")
            for report in reports:
                with self.subTest(role=user.role, report=report):
                    self.client.force_login(user)
                    response = self.client.get(self.report_url(report))
                    self.assertEqual(response.status_code, 403)

    def test_worker_is_denied_reports_dashboard(self):
        self.client.force_login(self.worker)
        response = self.client.get(reverse("reports:dashboard"))
        self.assertEqual(response.status_code, 403)

    def test_exports_use_the_filtered_report_data(self):
        self.client.force_login(self.farmer)

        for export_format, expected_type in (
            ("csv", "text/csv"),
            (
                "xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
            ("pdf", "application/pdf"),
        ):
            with self.subTest(format=export_format):
                response = self.client.get(
                    reverse("reports:export", args=[export_format]),
                    {"report": "harvest", "period": "this_month"},
                )
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response["Content-Type"].startswith(expected_type))
                self.assertIn(b"attachment;", response["Content-Disposition"].encode())

    def test_stock_report_counts_only_completed_drying_output_and_sales(self):
        older_harvest = self.create_harvest(
            self.plot,
            "5.000",
            "kg",
            harvest_date=self.today - timedelta(days=40),
        )
        drying = DryingRecord.objects.create(
            harvest_record=older_harvest,
            fresh_quantity=Decimal("5.000"),
            fresh_quantity_unit="kg",
            started_at=timezone.now() - timedelta(hours=2),
            completed_at=timezone.now() - timedelta(hours=1),
            dried_quantity=Decimal("1.000"),
            dried_quantity_unit="kg",
            status=DryingStatus.COMPLETED,
            recorded_by=self.farmer,
        )
        CardamomSale.objects.create(
            drying_record=drying,
            sale_date=self.today,
            buyer_name="Local buyer",
            quantity_sold=Decimal("0.250"),
            quantity_unit="kg",
            price_per_kg=Decimal("1000.00"),
            amount_received=Decimal("100.00"),
            recorded_by=self.farmer,
        )
        self.client.force_login(self.farmer)

        response = self.client.get(self.report_url("stock_sales"))

        self.assertEqual(response.status_code, 200)
        summary = {
            item["label"]: item["value"]
            for item in response.context["report"]["summary"]
        }
        self.assertEqual(summary["Dried stock available (kg)"], "0.750")
        self.assertEqual(summary["Stock sold in period (kg)"], "0.250")
        self.assertEqual(len(response.context["report"]["table"]["rows"]), 1)

    def test_financial_report_separates_profit_from_recorded_cash_flow(self):
        drying = DryingRecord.objects.create(
            harvest_record=self.harvest,
            fresh_quantity=Decimal("5.000"),
            fresh_quantity_unit="kg",
            started_at=timezone.now() - timedelta(hours=2),
            completed_at=timezone.now() - timedelta(hours=1),
            dried_quantity=Decimal("1.000"),
            dried_quantity_unit="kg",
            status=DryingStatus.COMPLETED,
            recorded_by=self.farmer,
        )
        CardamomSale.objects.create(
            drying_record=drying,
            sale_date=self.today,
            buyer_name="Local buyer",
            quantity_sold=Decimal("1.000"),
            quantity_unit="kg",
            price_per_kg=Decimal("1000.00"),
            amount_received=Decimal("400.00"),
            recorded_by=self.farmer,
        )
        ManualExpense.objects.create(
            expense_date=self.today,
            category=ManualExpense.Category.OTHER,
            title="Equipment repair",
            amount=Decimal("600.00"),
            amount_paid=Decimal("100.00"),
            created_by=self.farmer,
        )
        self.client.force_login(self.farmer)

        response = self.client.get(self.report_url("finance"))

        self.assertEqual(response.status_code, 200)
        summary = {
            item["label"]: item["value"]
            for item in response.context["report"]["summary"]
        }
        self.assertEqual(summary["Net profit (₹)"], "400.00")
        self.assertEqual(summary["Income received (₹)"], "400.00")
        self.assertEqual(summary["Expenses paid (₹)"], "100.00")
        self.assertEqual(summary["Cash flow net (₹)"], "300.00")

    def test_invalid_export_filter_does_not_export_empty_success_response(self):
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("reports:export", args=["csv"]),
            {"report": "harvest", "period": "custom"},
        )

        self.assertEqual(response.status_code, 400)
