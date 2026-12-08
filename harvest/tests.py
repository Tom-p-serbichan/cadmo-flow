from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from attendance.models import Attendance
from finance.models import SalaryStatement
from plantation.models import Plot
from tasks.models import TaskAssignment, WorkTask
from workers.models import Worker

from .models import HarvestRecord


User = get_user_model()


class HarvestManagementTests(TestCase):
    def setUp(self):
        self.farmer = User.objects.create_user(
            username="harvest-farmer",
            password="Secure-test-password-2026",
            role=User.Role.FARMER,
        )
        self.supervisor = User.objects.create_user(
            username="harvest-supervisor",
            password="Secure-test-password-2026",
            role=User.Role.SUPERVISOR,
        )
        self.other_supervisor = User.objects.create_user(
            username="other-harvest-supervisor",
            password="Secure-test-password-2026",
            role=User.Role.SUPERVISOR,
        )
        self.worker_user = User.objects.create_user(
            username="harvest-worker",
            first_name="Asha",
            password="Secure-test-password-2026",
            role=User.Role.WORKER,
        )
        self.worker = Worker.objects.create(
            user=self.worker_user,
            phone_number="9888000021",
            daily_wage="700.00",
            assigned_supervisor=self.supervisor,
        )
        self.other_worker_user = User.objects.create_user(
            username="other-harvest-worker",
            first_name="Ravi",
            password="Secure-test-password-2026",
            role=User.Role.WORKER,
        )
        self.other_worker = Worker.objects.create(
            user=self.other_worker_user,
            phone_number="9888000022",
            daily_wage="710.00",
            assigned_supervisor=self.other_supervisor,
        )
        self.today = timezone.localdate()
        self.plot = self.create_plot("Harvest north plot")
        self.other_plot = self.create_plot("Harvest south plot")
        self.harvest_task = self.create_task(self.plot, self.supervisor)
        self.other_task = self.create_task(self.other_plot, self.other_supervisor)

    def create_plot(self, name):
        return Plot.objects.create(
            name=name,
            area_acres=Decimal("2.50"),
            soil_type="Laterite",
            cardamom_variety="Green Gold",
            planting_date=date(2023, 6, 15),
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
        worker = (
            self.worker if supervisor == self.supervisor else self.other_worker
        )
        TaskAssignment.objects.create(task=task, worker=worker)
        return task

    def create_record(
        self,
        *,
        plot=None,
        quantity="10.000",
        unit=HarvestRecord.QuantityUnit.KILOGRAM,
        harvest_date=None,
        recorded_by=None,
        supervisor=None,
        task=None,
        workers=None,
    ):
        record = HarvestRecord.objects.create(
            harvest_date=harvest_date or self.today,
            plot=plot or self.plot,
            quantity=Decimal(quantity),
            quantity_unit=unit,
            quality_grade="Grade A",
            supervisor=supervisor or self.supervisor,
            related_task=task,
            remarks="Harvest collected and weighed.",
            recorded_by=recorded_by or self.farmer,
        )
        if workers:
            record.workers.set(workers)
        return record

    def harvest_post_data(self, **overrides):
        data = {
            "harvest_date": self.today.isoformat(),
            "plot": str(self.plot.pk),
            "quantity": "12.750",
            "quantity_unit": HarvestRecord.QuantityUnit.KILOGRAM,
            "quality_grade": "Grade A",
            "supervisor": str(self.supervisor.pk),
            "workers": [str(self.worker.pk), str(self.other_worker.pk)],
            "related_task": str(self.harvest_task.pk),
            "remarks": "Morning collection.",
        }
        data.update(overrides)
        return data

    def test_farmer_records_harvest_with_multiple_workers_and_task(self):
        self.client.force_login(self.farmer)
        attendance_count = Attendance.objects.count()
        salary_count = SalaryStatement.objects.count()

        response = self.client.post(
            reverse("harvest:create"),
            self.harvest_post_data(),
        )

        self.assertEqual(response.status_code, 302)
        record = HarvestRecord.objects.get()
        self.assertEqual(record.harvest_code, f"HRV-{record.pk:06d}")
        self.assertEqual(record.recorded_by, self.farmer)
        self.assertEqual(record.plot, self.plot)
        self.assertEqual(record.related_task, self.harvest_task)
        self.assertEqual(record.workers.count(), 2)
        self.assertEqual(Attendance.objects.count(), attendance_count)
        self.assertEqual(SalaryStatement.objects.count(), salary_count)

    def test_quantity_and_future_date_are_rejected(self):
        self.client.force_login(self.farmer)
        response = self.client.post(
            reverse("harvest:create"),
            self.harvest_post_data(quantity="0"),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(HarvestRecord.objects.exists())

        response = self.client.post(
            reverse("harvest:create"),
            self.harvest_post_data(
                harvest_date=(self.today + timedelta(days=1)).isoformat()
            ),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(HarvestRecord.objects.exists())

    def test_task_must_be_harvesting_task_for_the_same_plot(self):
        non_harvest_task = WorkTask.objects.create(
            title="Weed north plot",
            activity_type=WorkTask.ActivityType.WEEDING,
            plot=self.plot,
            assigned_supervisor=self.supervisor,
            start_date=self.today,
            deadline=self.today + timedelta(days=1),
            created_by=self.farmer,
        )
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("harvest:create"),
            self.harvest_post_data(related_task=str(non_harvest_task.pk)),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(HarvestRecord.objects.exists())

        response = self.client.post(
            reverse("harvest:create"),
            self.harvest_post_data(
                related_task=str(self.other_task.pk),
            ),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(HarvestRecord.objects.exists())

    def test_list_filters_by_date_plot_month_and_year(self):
        matching = self.create_record(
            harvest_date=date(self.today.year, self.today.month, 1),
            plot=self.plot,
        )
        self.create_record(
            harvest_date=date(2024, 1, 15),
            plot=self.other_plot,
            quantity="4.000",
            unit=HarvestRecord.QuantityUnit.GRAM,
        )
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("harvest:list"),
            {
                "date_from": date(self.today.year, self.today.month, 1).isoformat(),
                "date_to": self.today.isoformat(),
                "plot": str(self.plot.pk),
                "month": str(self.today.month),
                "year": str(self.today.year),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [record.pk for record in response.context["page_obj"].object_list],
            [matching.pk],
        )

    def test_dashboard_sums_and_charts_keep_units_separate(self):
        self.create_record(quantity="12.500", unit=HarvestRecord.QuantityUnit.KILOGRAM)
        self.create_record(quantity="500.000", unit=HarvestRecord.QuantityUnit.GRAM)
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("harvest:dashboard"))

        self.assertEqual(response.status_code, 200)
        totals = {
            item["unit"]: item["total"]
            for item in response.context["all_time_totals"]
        }
        self.assertEqual(totals["kg"], Decimal("12.500"))
        self.assertEqual(totals["g"], Decimal("500.000"))
        self.assertEqual(
            {
                item["unit"]: item["total"]
                for item in response.context["today_totals"]
            },
            totals,
        )
        self.assertEqual(
            {
                item["unit"]: item["total"]
                for item in response.context["month_totals"]
            },
            totals,
        )
        self.assertEqual(
            response.context["plot_count"],
            1,
        )
        monthly_datasets = response.context["monthly_chart"]["datasets"]
        self.assertEqual(
            {dataset["label"] for dataset in monthly_datasets},
            {"Kilograms (kg)", "Grams (g)"},
        )
        self.assertEqual(
            len(response.context["daily_chart"]["datasets"]),
            2,
        )

    def test_selected_period_comparison_uses_actual_records_and_units(self):
        previous_period = self.today - timedelta(days=35)
        comparison_period = self.today - timedelta(days=5)
        self.create_record(
            quantity="8.000",
            harvest_date=previous_period,
            unit=HarvestRecord.QuantityUnit.KILOGRAM,
        )
        self.create_record(
            quantity="350.000",
            harvest_date=comparison_period,
            unit=HarvestRecord.QuantityUnit.GRAM,
        )
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("harvest:dashboard"),
            {
                "date_from": previous_period.isoformat(),
                "date_to": previous_period.isoformat(),
                "compare_from": comparison_period.isoformat(),
                "compare_to": comparison_period.isoformat(),
            },
        )

        comparison = response.context["comparison_chart"]
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            {dataset["label"] for dataset in comparison["datasets"]},
            {"Kilograms (kg)", "Grams (g)"},
        )
        comparison_values = {
            dataset["label"]: dataset["data"]
            for dataset in comparison["datasets"]
        }
        self.assertEqual(comparison_values["Kilograms (kg)"], [8.0, 0.0])
        self.assertEqual(comparison_values["Grams (g)"], [0.0, 350.0])

    def test_plot_detail_displays_harvest_and_monthly_summary(self):
        record = self.create_record(quantity="6.250")
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("plantation:plot_detail", args=(self.plot.pk,))
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["harvest_totals"][0]["total"], Decimal("6.250"))
        self.assertEqual(response.context["latest_harvest"], record)
        self.assertContains(response, record.harvest_code)
        self.assertContains(response, "Monthly production")

    def test_supervisor_scope_creation_and_update_permissions(self):
        other_plot_record = self.create_record(
            plot=self.other_plot,
            task=self.other_task,
            recorded_by=self.other_supervisor,
            supervisor=self.other_supervisor,
            workers=[self.other_worker],
        )
        farmer_record = self.create_record(
            task=self.harvest_task,
            workers=[self.worker],
        )
        self.client.force_login(self.supervisor)

        response = self.client.get(reverse("harvest:list"))
        self.assertEqual(response.status_code, 200)
        visible_ids = {
            record.pk for record in response.context["page_obj"].object_list
        }
        self.assertEqual(visible_ids, {farmer_record.pk})

        response = self.client.post(
            reverse("harvest:create"),
            self.harvest_post_data(
                workers=[str(self.worker.pk)],
                supervisor="",
            ),
        )
        self.assertEqual(response.status_code, 302)
        created = HarvestRecord.objects.exclude(
            pk__in=(farmer_record.pk, other_plot_record.pk)
        ).get()
        self.assertEqual(created.recorded_by, self.supervisor)
        self.assertEqual(created.supervisor, self.supervisor)

        response = self.client.post(
            reverse("harvest:update", args=(created.pk,)),
            self.harvest_post_data(
                quantity="14.000",
                workers=[str(self.worker.pk)],
                supervisor="",
            ),
        )
        self.assertEqual(response.status_code, 302)
        created.refresh_from_db()
        self.assertEqual(created.quantity, Decimal("14.000"))

        response = self.client.post(
            reverse("harvest:update", args=(farmer_record.pk,)),
            self.harvest_post_data(workers=[str(self.worker.pk)]),
        )
        self.assertEqual(response.status_code, 404)

        response = self.client.post(
            reverse("harvest:create"),
            self.harvest_post_data(
                plot=str(self.other_plot.pk),
                workers=[str(self.worker.pk)],
            ),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(HarvestRecord.objects.count(), 3)

    def test_farmer_delete_requires_confirmation(self):
        record = self.create_record()
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("harvest:delete", args=(record.pk,)))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(HarvestRecord.objects.filter(pk=record.pk).exists())

        response = self.client.post(
            reverse("harvest:delete", args=(record.pk,)),
            {"confirm": "yes"},
        )
        self.assertRedirects(
            response,
            reverse("harvest:list"),
            fetch_redirect_response=False,
        )
        self.assertFalse(HarvestRecord.objects.filter(pk=record.pk).exists())

    def test_farmer_can_view_and_edit_harvest_details(self):
        record = self.create_record(
            quantity="6.250",
            task=self.harvest_task,
            workers=[self.worker],
        )
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("harvest:detail", args=(record.pk,))
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, record.harvest_code)
        self.assertContains(response, self.worker_user.first_name)

        response = self.client.post(
            reverse("harvest:update", args=(record.pk,)),
            self.harvest_post_data(
                quantity="8.500",
                workers=[str(self.worker.pk)],
            ),
        )
        self.assertEqual(response.status_code, 302)
        record.refresh_from_db()
        self.assertEqual(record.quantity, Decimal("8.500"))

    def test_worker_cannot_access_harvest_administration_but_sees_linked_task_info(self):
        record = self.create_record(
            task=self.harvest_task,
            workers=[self.worker],
        )
        self.client.force_login(self.worker_user)

        for route in (
            reverse("harvest:dashboard"),
            reverse("harvest:list"),
            reverse("harvest:create"),
            reverse("harvest:detail", args=(record.pk,)),
        ):
            with self.subTest(route=route):
                response = self.client.get(route)
                self.assertEqual(response.status_code, 403)

        response = self.client.get(
            reverse("tasks:detail", args=(self.harvest_task.pk,))
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, record.harvest_code)
        self.assertNotContains(
            response,
            reverse("harvest:detail", args=(record.pk,)),
        )

    def test_worker_not_linked_to_harvest_does_not_see_task_harvest_details(self):
        record = self.create_record(
            task=self.harvest_task,
            workers=[self.worker],
        )
        TaskAssignment.objects.create(
            task=self.harvest_task,
            worker=self.other_worker,
        )
        self.client.force_login(self.other_worker_user)

        response = self.client.get(
            reverse("tasks:detail", args=(self.harvest_task.pk,))
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, record.harvest_code)
