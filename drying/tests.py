from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from harvest.models import HarvestRecord
from plantation.models import Plot
from tasks.models import TaskAssignment, WorkTask
from workers.models import Worker

from .forms import DryingRecordForm
from .models import DryingRecord, DryingStatus
from .quantities import (
    dried_quantity_in_grams,
    harvest_quantity_in_grams,
)


User = get_user_model()


class DryingManagementTests(TestCase):
    def setUp(self):
        self.farmer = User.objects.create_user(
            username="drying-farmer",
            password="Secure-test-password-2026",
            role=User.Role.FARMER,
        )
        self.supervisor = User.objects.create_user(
            username="drying-supervisor",
            password="Secure-test-password-2026",
            role=User.Role.SUPERVISOR,
        )
        self.other_supervisor = User.objects.create_user(
            username="other-drying-supervisor",
            password="Secure-test-password-2026",
            role=User.Role.SUPERVISOR,
        )
        self.worker_user = User.objects.create_user(
            username="drying-worker",
            password="Secure-test-password-2026",
            role=User.Role.WORKER,
        )
        self.worker = Worker.objects.create(
            user=self.worker_user,
            phone_number="9888000081",
            daily_wage=Decimal("650.00"),
            assigned_supervisor=self.supervisor,
        )
        self.today = timezone.localdate()
        self.plot = self.create_plot("Drying north plot")
        self.other_plot = self.create_plot("Drying south plot")
        self.task = self.create_task(self.plot, self.supervisor)
        self.other_task = self.create_task(self.other_plot, self.other_supervisor)
        self.harvest = self.create_harvest(self.plot)
        self.other_harvest = self.create_harvest(self.other_plot)

    def create_plot(self, name):
        return Plot.objects.create(
            name=name,
            area_acres=Decimal("1.25"),
            soil_type="Laterite",
            cardamom_variety="Green Gold",
            planting_date=date(2023, 5, 10),
            planting_year=2023,
            created_by=self.farmer,
        )

    def create_task(self, plot, supervisor):
        task = WorkTask.objects.create(
            title=f"Harvest {plot.name}",
            activity_type=WorkTask.ActivityType.HARVESTING,
            plot=plot,
            assigned_supervisor=supervisor,
            start_date=self.today,
            deadline=self.today + timedelta(days=1),
            created_by=self.farmer,
        )
        if supervisor == self.supervisor:
            TaskAssignment.objects.create(task=task, worker=self.worker)
        return task

    def create_harvest(self, plot, *, quantity="10.000", unit="kg"):
        return HarvestRecord.objects.create(
            harvest_date=self.today,
            plot=plot,
            quantity=Decimal(quantity),
            quantity_unit=unit,
            quality_grade="Grade A",
            recorded_by=self.farmer,
        )

    def create_drying(
        self,
        harvest=None,
        *,
        status=DryingStatus.COMPLETED,
        fresh_quantity=Decimal("10.000"),
        fresh_unit="kg",
        dried_quantity=Decimal("5.000"),
        dried_unit="kg",
        recorded_by=None,
    ):
        now = timezone.now()
        record = DryingRecord(
            harvest_record=harvest or self.harvest,
            fresh_quantity=fresh_quantity,
            fresh_quantity_unit=fresh_unit,
            drying_method=DryingRecord.Method.MACHINE,
            machine_identifier="Dryer A",
            status=status,
            recorded_by=recorded_by or self.farmer,
        )
        if status == DryingStatus.IN_PROGRESS:
            record.started_at = now - timedelta(hours=1)
        elif status == DryingStatus.COMPLETED:
            record.started_at = now - timedelta(hours=2)
            record.completed_at = now - timedelta(hours=1)
            record.dried_quantity = dried_quantity
            record.dried_quantity_unit = dried_unit
        record.full_clean()
        record.save()
        return record

    def test_completed_batch_calculates_weight_loss_yield_and_stock(self):
        record = self.create_drying()

        self.assertEqual(record.fresh_quantity_grams, Decimal("10000.000"))
        self.assertEqual(record.dried_quantity_grams, Decimal("5000.000"))
        self.assertEqual(record.weight_loss_kg, Decimal("5.000"))
        self.assertEqual(record.yield_percentage, Decimal("50.00"))
        self.assertEqual(record.available_quantity, Decimal("5.000"))
        self.assertEqual(record.stock_status, DryingRecord.StockStatus.AVAILABLE)

    def test_full_harvest_is_snapshotted_and_snapshot_cannot_be_changed(self):
        record = self.create_drying()
        record.fresh_quantity = Decimal("9.000")

        with self.assertRaises(ValidationError):
            record.full_clean()

        self.assertEqual(record.harvest_record.quantity, Decimal("10.000"))

    def test_bag_harvest_cannot_be_converted_without_actual_weight(self):
        harvest = self.create_harvest(
            self.plot,
            quantity="3.000",
            unit=HarvestRecord.QuantityUnit.BAG,
        )
        form = DryingRecordForm(
            {
                "harvest_record": harvest.pk,
                "drying_method": "machine",
                "status": DryingStatus.NOT_STARTED,
            },
            user=self.farmer,
        )

        self.assertFalse(form.is_valid())
        self.assertFalse(
            form.fields["harvest_record"].queryset.filter(pk=harvest.pk).exists()
        )
        with self.assertRaises(ValueError):
            harvest_quantity_in_grams(Decimal("3"), "bag")
        with self.assertRaises(ValidationError):
            DryingRecord(
                harvest_record=harvest,
                fresh_quantity=Decimal("3.000"),
                fresh_quantity_unit="bag",
                recorded_by=self.farmer,
            ).full_clean()

    def test_database_prevents_a_second_batch_for_the_same_harvest(self):
        self.create_drying()
        duplicate = DryingRecord(
            harvest_record=self.harvest,
            fresh_quantity=Decimal("10.000"),
            fresh_quantity_unit="kg",
            recorded_by=self.farmer,
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            duplicate.save()

    def test_completed_batch_cannot_be_reopened_or_reduce_output_below_sales(self):
        record = self.create_drying()
        record.status = DryingStatus.IN_PROGRESS
        with self.assertRaises(ValidationError):
            record.full_clean()

        from finance.models import CardamomSale

        CardamomSale.objects.create(
            drying_record=record,
            sale_date=self.today,
            buyer_name="Local buyer",
            quantity_sold=Decimal("4.000"),
            quantity_unit="kg",
            price_per_kg=Decimal("100.00"),
            amount_received=Decimal("0.00"),
            recorded_by=self.farmer,
        )
        record.dried_quantity = Decimal("3.000")
        with self.assertRaises(ValidationError):
            record.full_clean()

    def test_form_accepts_valid_in_progress_batch_and_captures_full_harvest(self):
        started = (timezone.now() - timedelta(minutes=30)).strftime(
            "%Y-%m-%dT%H:%M"
        )
        form = DryingRecordForm(
            {
                "harvest_record": self.harvest.pk,
                "status": DryingStatus.IN_PROGRESS,
                "started_at": started,
                "machine_identifier": "Dryer B",
            },
            user=self.farmer,
        )

        self.assertTrue(form.is_valid(), form.errors)
        record = form.save(commit=False)
        record.recorded_by = self.farmer
        record.full_clean()
        record.save()
        self.assertEqual(record.fresh_quantity, self.harvest.quantity)
        self.assertEqual(record.fresh_quantity_unit, self.harvest.quantity_unit)

    def test_farmer_supervisor_scope_and_worker_denial(self):
        own = self.create_drying(recorded_by=self.supervisor)
        other = self.create_drying(
            self.other_harvest,
            recorded_by=self.other_supervisor,
        )
        self.client.force_login(self.farmer)
        response = self.client.get(reverse("drying:detail", args=[other.pk]))
        self.assertEqual(response.status_code, 200)

        self.client.force_login(self.supervisor)
        response = self.client.get(reverse("drying:detail", args=[own.pk]))
        self.assertEqual(response.status_code, 200)
        response = self.client.get(reverse("drying:detail", args=[other.pk]))
        self.assertEqual(response.status_code, 404)

        self.client.force_login(self.worker_user)
        response = self.client.get(reverse("drying:dashboard"))
        self.assertEqual(response.status_code, 403)

    def test_supervisor_can_edit_only_batches_they_recorded(self):
        own = self.create_drying(recorded_by=self.supervisor)
        another = self.create_drying(
            self.create_harvest(self.plot, quantity="2.000"),
            recorded_by=self.farmer,
            fresh_quantity=Decimal("2.000"),
            dried_quantity=Decimal("1.000"),
        )
        self.client.force_login(self.supervisor)
        self.assertEqual(
            self.client.get(reverse("drying:update", args=[own.pk])).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                reverse("drying:update", args=[another.pk])
            ).status_code,
            404,
        )

    def test_mass_conversion_uses_decimal_and_supported_units_only(self):
        self.assertEqual(
            dried_quantity_in_grams(Decimal("2.500"), "kg"),
            Decimal("2500.000"),
        )
        self.assertEqual(
            dried_quantity_in_grams(Decimal("2500"), "g"),
            Decimal("2500"),
        )
        with self.assertRaises(ValueError):
            dried_quantity_in_grams(Decimal("1"), "tonne")

    def test_drying_dashboard_renders_database_summaries_and_charts(self):
        self.create_drying()
        self.client.force_login(self.farmer)
        response = self.client.get(reverse("drying:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["completed_count"], 1)
        self.assertEqual(response.context["fresh_total_kg"], Decimal("10.000"))
        self.assertEqual(response.context["dried_total_kg"], Decimal("5.000"))
        self.assertEqual(response.context["average_yield"], Decimal("50.00"))
        self.assertEqual(
            response.context["monthly_chart"]["datasets"][1]["data"],
            [5.0],
        )

    def test_drying_history_form_detail_stock_and_create_pages_render(self):
        record = self.create_drying()
        self.client.force_login(self.farmer)

        pages = (
            self.client.get(reverse("drying:history")),
            self.client.get(reverse("drying:create")),
            self.client.get(reverse("drying:detail", args=[record.pk])),
            self.client.get(reverse("drying:stock")),
        )

        self.assertEqual([page.status_code for page in pages], [200, 200, 200, 200])
