from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from tasks.models import TaskAssignment, WorkTask
from workers.models import Worker

from .models import FertilizerApplication, MaintenanceActivity, Plot


User = get_user_model()


class PlantationManagementTests(TestCase):
    def setUp(self):
        self.farmer = User.objects.create_user(
            username="plantation-farmer",
            password="Secure-test-password-2026",
            role=User.Role.FARMER,
        )
        self.supervisor = User.objects.create_user(
            username="plantation-supervisor",
            password="Secure-test-password-2026",
            role=User.Role.SUPERVISOR,
        )
        self.other_supervisor = User.objects.create_user(
            username="other-plantation-supervisor",
            password="Secure-test-password-2026",
            role=User.Role.SUPERVISOR,
        )
        self.worker_user = User.objects.create_user(
            username="plantation-worker",
            password="Secure-test-password-2026",
            role=User.Role.WORKER,
        )
        self.worker = Worker.objects.create(
            user=self.worker_user,
            phone_number="9888000011",
            daily_wage="700.00",
            assigned_supervisor=self.supervisor,
        )
        self.today = timezone.localdate()
        self.plot = self.create_plot("North plot")
        self.other_plot = self.create_plot("South plot")

    def create_plot(self, name, *, is_active=True):
        return Plot.objects.create(
            name=name,
            area_acres=Decimal("2.50"),
            soil_type="Laterite",
            cardamom_variety="Green Gold",
            planting_date=date(2023, 6, 15),
            planting_year=2023,
            plant_count=1200,
            description="Cardamom beds on the north slope.",
            is_active=is_active,
            notes="Seasonal drainage check.",
            created_by=self.farmer,
        )

    def create_task(self, *, plot=None, supervisor=None):
        task = WorkTask.objects.create(
            title=f"Maintenance for {plot.name if plot else 'unassigned plot'}",
            activity_type=WorkTask.ActivityType.MAINTENANCE,
            plot=plot,
            assigned_supervisor=supervisor or self.supervisor,
            start_date=self.today,
            deadline=self.today + timedelta(days=2),
            priority=WorkTask.Priority.MEDIUM,
            created_by=self.farmer,
        )
        TaskAssignment.objects.create(task=task, worker=self.worker)
        return task

    def create_fertilizer(self, *, plot=None, name="Compost", unit="kg", date_value=None):
        return FertilizerApplication.objects.create(
            plot=plot or self.plot,
            fertilizer_name=name,
            category=FertilizerApplication.Category.ORGANIC,
            quantity=Decimal("5.250"),
            quantity_unit=unit,
            application_date=date_value or self.today,
            application_method=FertilizerApplication.ApplicationMethod.RING,
            applied_by=self.farmer,
            cost=Decimal("125.00"),
            remarks="Recorded after actual use.",
        )

    def create_activity(self, *, plot=None, task=None):
        activity = MaintenanceActivity.objects.create(
            plot=plot or self.plot,
            activity_type=MaintenanceActivity.ActivityType.WEEDING,
            activity_date=self.today,
            description="Weeded around the plants.",
            related_task=task,
            cost=Decimal("300.00"),
            remarks="Completed in the morning.",
            recorded_by=self.farmer,
        )
        activity.workers.add(self.worker)
        return activity

    def test_farmer_can_create_plot_and_generated_plot_id_is_shown(self):
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("plantation:plot_create"),
            {
                "name": "East terrace",
                "area_acres": "3.75",
                "soil_type": "Loam",
                "cardamom_variety": "Malabar",
                "planting_date": "2022-05-10",
                "planting_year": "2022",
                "plant_count": "1500",
                "description": "Upper terrace.",
                "is_active": "on",
                "notes": "Check water channel.",
            },
        )

        self.assertEqual(response.status_code, 302)
        plot = Plot.objects.get(name="East terrace")
        self.assertEqual(plot.plot_code, f"PLT-{plot.pk:06d}")
        self.assertRedirects(
            response,
            reverse("plantation:plot_detail", args=(plot.pk,)),
            fetch_redirect_response=False,
        )

    def test_plot_form_rejects_nonpositive_area_and_missing_planting_details(self):
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("plantation:plot_create"),
            {
                "name": "Invalid plot",
                "area_acres": "0",
                "soil_type": "Clay",
                "cardamom_variety": "Malabar",
                "planting_date": "",
                "planting_year": "",
                "plant_count": "",
                "description": "",
                "notes": "",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Plot.objects.filter(name="Invalid plot").exists())

    def test_farmer_can_edit_and_toggle_plot_status(self):
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("plantation:plot_update", args=(self.plot.pk,)),
            {
                "name": "North plot updated",
                "area_acres": "2.75",
                "soil_type": "Loam",
                "cardamom_variety": "Green Gold",
                "planting_date": "2023-06-15",
                "planting_year": "2023",
                "plant_count": "1300",
                "description": "Updated description.",
                "is_active": "on",
                "notes": "",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.plot.refresh_from_db()
        self.assertEqual(self.plot.area_acres, Decimal("2.75"))
        self.assertEqual(self.plot.plant_count, 1300)

        response = self.client.post(
            reverse("plantation:plot_toggle", args=(self.plot.pk,))
        )
        self.plot.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertFalse(self.plot.is_active)

        response = self.client.post(
            reverse("plantation:plot_toggle", args=(self.plot.pk,))
        )
        self.plot.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.plot.is_active)

    def test_farmer_can_record_and_filter_fertilizer_applications(self):
        self.client.force_login(self.farmer)
        response = self.client.post(
            reverse("plantation:fertilizer_create"),
            {
                "plot": str(self.plot.pk),
                "fertilizer_name": "Neem cake",
                "category": FertilizerApplication.Category.ORGANIC,
                "quantity": "12.500",
                "quantity_unit": FertilizerApplication.QuantityUnit.KILOGRAM,
                "application_date": self.today.isoformat(),
                "application_method": FertilizerApplication.ApplicationMethod.RING,
                "cost": "420.00",
                "remarks": "Application logged.",
            },
        )

        self.assertEqual(response.status_code, 302)
        application = FertilizerApplication.objects.get(fertilizer_name="Neem cake")
        self.assertEqual(application.applied_by, self.farmer)
        self.assertEqual(application.application_code, f"FERT-{application.pk:06d}")

        self.create_fertilizer(unit=FertilizerApplication.QuantityUnit.LITRE)
        response = self.client.get(
            reverse("plantation:fertilizer_list"),
            {
                "plot": str(self.plot.pk),
                "date_from": self.today.isoformat(),
                "date_to": self.today.isoformat(),
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_obj"].paginator.count, 2)
        totals = {
            entry["quantity_unit"]: entry["total_quantity"]
            for entry in response.context["usage_by_unit"]
        }
        self.assertEqual(totals["kg"], Decimal("12.500"))
        self.assertEqual(totals["l"], Decimal("5.250"))

    def test_fertilizer_quantity_must_be_positive(self):
        self.client.force_login(self.farmer)
        response = self.client.post(
            reverse("plantation:fertilizer_create"),
            {
                "plot": str(self.plot.pk),
                "fertilizer_name": "Invalid quantity",
                "category": FertilizerApplication.Category.ORGANIC,
                "quantity": "0",
                "quantity_unit": FertilizerApplication.QuantityUnit.KILOGRAM,
                "application_date": self.today.isoformat(),
                "application_method": FertilizerApplication.ApplicationMethod.RING,
                "cost": "",
                "remarks": "",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            FertilizerApplication.objects.filter(
                fertilizer_name="Invalid quantity"
            ).exists()
        )

    def test_supervisor_can_record_fertilizer_only_on_task_authorized_plot(self):
        task = self.create_task(plot=self.plot, supervisor=self.supervisor)
        self.client.force_login(self.supervisor)
        data = {
            "plot": str(self.plot.pk),
            "fertilizer_name": "Authorized input",
            "category": FertilizerApplication.Category.ORGANIC,
            "quantity": "2.000",
            "quantity_unit": FertilizerApplication.QuantityUnit.KILOGRAM,
            "application_date": self.today.isoformat(),
            "application_method": FertilizerApplication.ApplicationMethod.BROADCAST,
            "cost": "",
            "remarks": "",
        }

        response = self.client.post(reverse("plantation:fertilizer_create"), data)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            FertilizerApplication.objects.filter(
                plot=self.plot,
                applied_by=self.supervisor,
            ).exists()
        )

        response = self.client.post(
            reverse("plantation:fertilizer_create"),
            {**data, "plot": str(self.other_plot.pk)},
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            FertilizerApplication.objects.filter(
                plot=self.other_plot,
                applied_by=self.supervisor,
            ).exists()
        )
        self.assertEqual(
            self.client.get(
                reverse("plantation:plot_detail", args=(self.other_plot.pk,))
            ).status_code,
            404,
        )
        self.assertEqual(task.plot, self.plot)

    def test_farmer_can_edit_a_fertilizer_record(self):
        application = self.create_fertilizer()
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("plantation:fertilizer_update", args=(application.pk,)),
            {
                "plot": str(self.plot.pk),
                "fertilizer_name": "Updated compost",
                "category": FertilizerApplication.Category.ORGANIC,
                "quantity": "8.000",
                "quantity_unit": FertilizerApplication.QuantityUnit.KILOGRAM,
                "application_date": self.today.isoformat(),
                "application_method": FertilizerApplication.ApplicationMethod.FOLIAR,
                "cost": "140.00",
                "remarks": "Corrected record.",
            },
        )

        self.assertEqual(response.status_code, 302)
        application.refresh_from_db()
        self.assertEqual(application.fertilizer_name, "Updated compost")
        self.assertEqual(application.quantity, Decimal("8.000"))

    def test_supervisor_can_record_plot_maintenance_with_workers_and_task(self):
        task = self.create_task(plot=self.plot, supervisor=self.supervisor)
        self.client.force_login(self.supervisor)

        response = self.client.post(
            reverse("plantation:maintenance_create"),
            {
                "plot": str(self.plot.pk),
                "activity_type": MaintenanceActivity.ActivityType.WEEDING,
                "activity_date": self.today.isoformat(),
                "description": "Completed the west-side weeding.",
                "workers": [str(self.worker.pk)],
                "related_task": str(task.pk),
                "cost": "350.00",
                "remarks": "Work checked.",
            },
        )

        self.assertEqual(response.status_code, 302)
        activity = MaintenanceActivity.objects.get(
            description="Completed the west-side weeding."
        )
        self.assertEqual(activity.recorded_by, self.supervisor)
        self.assertEqual(activity.related_task, task)
        self.assertEqual(list(activity.workers.all()), [self.worker])
        self.assertEqual(activity.activity_code, f"ACT-{activity.pk:06d}")

    def test_maintenance_activity_rejects_task_from_another_plot(self):
        task = self.create_task(plot=self.other_plot)
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("plantation:maintenance_create"),
            {
                "plot": str(self.plot.pk),
                "activity_type": MaintenanceActivity.ActivityType.PRUNING,
                "activity_date": self.today.isoformat(),
                "description": "Pruned the plants.",
                "workers": [str(self.worker.pk)],
                "related_task": str(task.pk),
                "cost": "",
                "remarks": "",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            MaintenanceActivity.objects.filter(
                description="Pruned the plants."
            ).exists()
        )

    def test_plot_detail_displays_activity_fertilizer_and_harvest_empty_state(self):
        task = self.create_task(plot=self.plot)
        activity = self.create_activity(task=task)
        fertilizer = self.create_fertilizer()
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("plantation:plot_detail", args=(self.plot.pk,))
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.plot.plot_code)
        self.assertContains(response, activity.activity_code)
        self.assertContains(response, fertilizer.application_code)
        self.assertContains(response, "No harvest records have been recorded for this plot.")
        self.assertEqual(response.context["related_tasks"].count(), 1)

    def test_overview_totals_and_plot_activity_summaries_use_database_records(self):
        self.create_activity()
        self.create_fertilizer()
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("plantation:overview"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_plots"], 2)
        self.assertEqual(response.context["active_plots"], 2)
        self.assertEqual(response.context["total_area"], Decimal("5.00"))
        self.assertEqual(response.context["total_plants"], 2400)
        summary = next(
            plot
            for plot in response.context["plot_summaries"]
            if plot.pk == self.plot.pk
        )
        self.assertEqual(summary.maintenance_count, 1)
        self.assertEqual(summary.fertilizer_count, 1)

    def test_inactive_plots_are_not_available_for_new_task_or_record_assignment(self):
        self.plot.is_active = False
        self.plot.save(update_fields=("is_active", "updated_at"))
        self.client.force_login(self.farmer)

        task_form_response = self.client.get(reverse("tasks:create"))
        self.assertFalse(
            task_form_response.context["form"].fields["plot"].queryset.filter(
                pk=self.plot.pk
            ).exists()
        )
        task_response = self.client.post(
            reverse("tasks:create"),
            {
                "title": "Task on inactive plot",
                "activity_type": WorkTask.ActivityType.WEEDING,
                "description": "",
                "plot": str(self.plot.pk),
                "assigned_supervisor": str(self.supervisor.pk),
                "workers": [str(self.worker.pk)],
                "start_date": self.today.isoformat(),
                "deadline": (self.today + timedelta(days=1)).isoformat(),
                "priority": WorkTask.Priority.MEDIUM,
                "instructions": "",
                "estimated_duration_hours": "",
            },
        )
        self.assertEqual(task_response.status_code, 200)
        self.assertFalse(WorkTask.objects.filter(title="Task on inactive plot").exists())
        fertilizer_form_response = self.client.get(
            reverse("plantation:fertilizer_create")
        )
        self.assertFalse(
            fertilizer_form_response.context["form"].fields["plot"].queryset.filter(
                pk=self.plot.pk
            ).exists()
        )
        activity_form_response = self.client.get(
            reverse("plantation:maintenance_create")
        )
        self.assertFalse(
            activity_form_response.context["form"].fields["plot"].queryset.filter(
                pk=self.plot.pk
            ).exists()
        )

    def test_farmer_can_create_task_linked_to_active_plot(self):
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("tasks:create"),
            {
                "title": "Fertilize north plot",
                "activity_type": WorkTask.ActivityType.FERTILIZER,
                "description": "Apply the recorded input to the north plot.",
                "plot": str(self.plot.pk),
                "assigned_supervisor": str(self.supervisor.pk),
                "workers": [str(self.worker.pk)],
                "start_date": self.today.isoformat(),
                "deadline": (self.today + timedelta(days=2)).isoformat(),
                "priority": WorkTask.Priority.MEDIUM,
                "instructions": "Follow the task instructions.",
                "estimated_duration_hours": "2.00",
            },
        )

        self.assertEqual(response.status_code, 302)
        task = WorkTask.objects.get(title="Fertilize north plot")
        self.assertEqual(task.plot, self.plot)
        detail = self.client.get(reverse("tasks:detail", args=(task.pk,)))
        self.assertContains(detail, self.plot.plot_code)
        self.assertContains(detail, self.plot.name)

    def test_worker_cannot_open_plantation_administration_but_sees_task_plot_summary(self):
        task = self.create_task(plot=self.plot)
        self.client.force_login(self.worker_user)

        for url in (
            reverse("plantation:overview"),
            reverse("plantation:plot_list"),
            reverse("plantation:plot_detail", args=(self.plot.pk,)),
            reverse("plantation:fertilizer_list"),
            reverse("plantation:maintenance_list"),
            reverse("plantation:plot_create"),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)

        response = self.client.get(reverse("tasks:detail", args=(task.pk,)))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.plot.plot_code)
        self.assertContains(response, self.plot.name)

    def test_supervisor_scope_is_derived_from_assigned_plot_tasks(self):
        self.create_task(plot=self.plot, supervisor=self.supervisor)
        self.create_task(plot=self.other_plot, supervisor=self.other_supervisor)
        self.client.force_login(self.supervisor)

        response = self.client.get(reverse("plantation:overview"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_plots"], 1)
        self.assertEqual(response.context["total_area"], Decimal("2.50"))
        self.assertEqual(
            self.client.get(
                reverse("plantation:plot_detail", args=(self.other_plot.pk,))
            ).status_code,
            404,
        )

    def test_supervisor_cannot_create_or_edit_plots_or_edit_fertilizer_records(self):
        application = self.create_fertilizer()
        self.client.force_login(self.supervisor)

        self.assertEqual(self.client.get(reverse("plantation:plot_create")).status_code, 403)
        self.assertEqual(
            self.client.get(
                reverse("plantation:plot_update", args=(self.plot.pk,))
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                reverse("plantation:fertilizer_update", args=(application.pk,))
            ).status_code,
            403,
        )

    def test_future_application_and_maintenance_dates_are_rejected(self):
        self.client.force_login(self.farmer)
        future_date = (self.today + timedelta(days=1)).isoformat()

        fertilizer_response = self.client.post(
            reverse("plantation:fertilizer_create"),
            {
                "plot": str(self.plot.pk),
                "fertilizer_name": "Future fertilizer",
                "category": FertilizerApplication.Category.ORGANIC,
                "quantity": "1.000",
                "quantity_unit": FertilizerApplication.QuantityUnit.KILOGRAM,
                "application_date": future_date,
                "application_method": FertilizerApplication.ApplicationMethod.RING,
                "cost": "",
                "remarks": "",
            },
        )
        maintenance_response = self.client.post(
            reverse("plantation:maintenance_create"),
            {
                "plot": str(self.plot.pk),
                "activity_type": MaintenanceActivity.ActivityType.PRUNING,
                "activity_date": future_date,
                "description": "Future activity.",
                "workers": [],
                "related_task": "",
                "cost": "",
                "remarks": "",
            },
        )

        self.assertEqual(fertilizer_response.status_code, 200)
        self.assertEqual(maintenance_response.status_code, 200)
        self.assertFalse(
            FertilizerApplication.objects.filter(
                fertilizer_name="Future fertilizer"
            ).exists()
        )
        self.assertFalse(
            MaintenanceActivity.objects.filter(
                description="Future activity."
            ).exists()
        )
