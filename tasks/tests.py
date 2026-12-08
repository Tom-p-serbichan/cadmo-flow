from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from attendance.models import Attendance
from finance.models import SalaryStatement
from workers.models import Worker

from .models import TaskActivity, TaskAssignment, WorkTask


User = get_user_model()


class DailyWorkManagementTests(TestCase):
    def setUp(self):
        self.farmer = User.objects.create_user(
            username="task-farmer",
            password="Secure-test-password-2026",
            role=User.Role.FARMER,
        )
        self.supervisor = User.objects.create_user(
            username="task-supervisor",
            password="Secure-test-password-2026",
            role=User.Role.SUPERVISOR,
        )
        self.other_supervisor = User.objects.create_user(
            username="other-task-supervisor",
            password="Secure-test-password-2026",
            role=User.Role.SUPERVISOR,
        )
        self.worker_user = User.objects.create_user(
            username="task-worker-one",
            first_name="Asha",
            password="Secure-test-password-2026",
            role=User.Role.WORKER,
        )
        self.worker = Worker.objects.create(
            user=self.worker_user,
            phone_number="9876543201",
            daily_wage=Decimal("700.00"),
            assigned_supervisor=self.supervisor,
        )
        self.second_worker_user = User.objects.create_user(
            username="task-worker-two",
            first_name="Mina",
            password="Secure-test-password-2026",
            role=User.Role.WORKER,
        )
        self.second_worker = Worker.objects.create(
            user=self.second_worker_user,
            phone_number="9876543202",
            daily_wage="710.00",
            assigned_supervisor=self.supervisor,
        )
        self.other_worker_user = User.objects.create_user(
            username="other-task-worker",
            first_name="Ravi",
            password="Secure-test-password-2026",
            role=User.Role.WORKER,
        )
        self.other_worker = Worker.objects.create(
            user=self.other_worker_user,
            phone_number="9876543203",
            daily_wage="720.00",
            assigned_supervisor=self.other_supervisor,
        )
        self.today = timezone.localdate()

    def create_task(
        self,
        *,
        workers=None,
        supervisor=None,
        status=WorkTask.Status.PENDING,
        start_date=None,
        deadline=None,
    ):
        task = WorkTask.objects.create(
            title="Prepare north plantation",
            activity_type=WorkTask.ActivityType.SOIL_PREPARATION,
            description="Prepare soil around the cardamom beds.",
            assigned_supervisor=supervisor or self.supervisor,
            start_date=start_date
            or (
                deadline
                if deadline and deadline < self.today
                else self.today
            ),
            deadline=deadline or self.today + timedelta(days=2),
            priority=WorkTask.Priority.HIGH,
            status=status,
            instructions="Use the marked paths.",
            estimated_duration_hours="3.50",
            created_by=self.farmer,
        )
        TaskAssignment.objects.bulk_create(
            [
                TaskAssignment(task=task, worker=worker)
                for worker in (workers or [self.worker])
            ]
        )
        TaskActivity.objects.create(
            task=task,
            actor=self.farmer,
            event_type=TaskActivity.EventType.CREATED,
            to_status=task.status,
            remarks="Task created.",
        )
        return task

    def test_farmer_creates_task_with_multiple_workers(self):
        self.client.force_login(self.farmer)
        attendance_count = Attendance.objects.count()

        response = self.client.post(
            reverse("tasks:create"),
            {
                "title": "Harvest east beds",
                "activity_type": WorkTask.ActivityType.HARVESTING,
                "description": "Collect ripe pods.",
                "assigned_supervisor": str(self.supervisor.pk),
                "workers": [str(self.worker.pk), str(self.second_worker.pk)],
                "start_date": self.today.isoformat(),
                "deadline": (self.today + timedelta(days=1)).isoformat(),
                "priority": WorkTask.Priority.URGENT,
                "instructions": "Bring harvest baskets.",
                "estimated_duration_hours": "4.00",
            },
        )

        self.assertEqual(response.status_code, 302)
        task = WorkTask.objects.get(title="Harvest east beds")
        self.assertEqual(task.task_code, f"TSK-{task.pk:06d}")
        self.assertEqual(task.status, WorkTask.Status.PENDING)
        self.assertEqual(task.assignments.count(), 2)
        self.assertEqual(Attendance.objects.count(), attendance_count)
        self.assertEqual(task.activity.get().event_type, TaskActivity.EventType.CREATED)

    def test_task_form_rejects_deadline_before_start_date(self):
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("tasks:create"),
            {
                "title": "Invalid date task",
                "activity_type": WorkTask.ActivityType.WEEDING,
                "assigned_supervisor": str(self.supervisor.pk),
                "workers": [str(self.worker.pk)],
                "start_date": (self.today + timedelta(days=2)).isoformat(),
                "deadline": self.today.isoformat(),
                "priority": WorkTask.Priority.MEDIUM,
                "instructions": "",
                "estimated_duration_hours": "",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(WorkTask.objects.filter(title="Invalid date task").exists())

    def test_supervisor_can_create_tasks_only_for_assigned_workers(self):
        self.client.force_login(self.supervisor)
        url = reverse("tasks:create")
        data = {
            "title": "Supervisor task",
            "activity_type": WorkTask.ActivityType.WEEDING,
            "workers": [str(self.worker.pk)],
            "start_date": self.today.isoformat(),
            "deadline": (self.today + timedelta(days=1)).isoformat(),
            "priority": WorkTask.Priority.MEDIUM,
            "instructions": "",
            "estimated_duration_hours": "",
        }

        response = self.client.post(url, data)
        task = WorkTask.objects.get(title="Supervisor task")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(task.assigned_supervisor, self.supervisor)
        self.assertEqual(list(task.workers.all()), [self.worker])

        invalid_data = {
            **data,
            "title": "Out of scope task",
            "workers": [str(self.other_worker.pk)],
        }
        response = self.client.post(url, invalid_data)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(WorkTask.objects.filter(title="Out of scope task").exists())

    def test_farmer_can_edit_task_reassign_workers_and_change_status(self):
        task = self.create_task()
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("tasks:update", args=(task.pk,)),
            {
                "title": "Updated task",
                "activity_type": WorkTask.ActivityType.MAINTENANCE,
                "description": "Updated work scope.",
                "assigned_supervisor": str(self.supervisor.pk),
                "workers": [str(self.second_worker.pk)],
                "start_date": self.today.isoformat(),
                "deadline": (self.today + timedelta(days=3)).isoformat(),
                "priority": WorkTask.Priority.HIGH,
                "status": WorkTask.Status.IN_PROGRESS,
                "instructions": "Review the plants.",
                "estimated_duration_hours": "2.00",
            },
        )

        self.assertEqual(response.status_code, 302)
        task.refresh_from_db()
        self.assertEqual(task.title, "Updated task")
        self.assertEqual(task.status, WorkTask.Status.IN_PROGRESS)
        self.assertEqual(list(task.workers.all()), [self.second_worker])
        self.assertTrue(
            task.activity.filter(
                event_type=TaskActivity.EventType.STATUS_CHANGED,
                from_status=WorkTask.Status.PENDING,
                to_status=WorkTask.Status.IN_PROGRESS,
            ).exists()
        )
        self.assertTrue(
            task.activity.filter(
                event_type=TaskActivity.EventType.ASSIGNMENT_CHANGED
            ).exists()
        )

    def test_supervisor_progress_is_limited_to_assigned_tasks(self):
        task = self.create_task()
        other_task = self.create_task(
            workers=[self.other_worker],
            supervisor=self.other_supervisor,
        )
        self.client.force_login(self.supervisor)

        response = self.client.post(
            reverse("tasks:progress", args=(task.pk,)),
            {"status": WorkTask.Status.IN_PROGRESS, "remarks": "Started weeding."},
        )
        task.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(task.status, WorkTask.Status.IN_PROGRESS)
        self.assertTrue(
            task.activity.filter(
                actor=self.supervisor,
                event_type=TaskActivity.EventType.STATUS_CHANGED,
            ).exists()
        )
        self.assertEqual(
            self.client.get(reverse("tasks:detail", args=(other_task.pk,))).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                reverse("tasks:progress", args=(other_task.pk,)),
                {"status": WorkTask.Status.IN_PROGRESS, "remarks": "No access."},
            ).status_code,
            404,
        )

    def test_supervisor_can_verify_completion_and_terminal_tasks_stay_terminal(self):
        task = self.create_task(status=WorkTask.Status.IN_PROGRESS)
        self.client.force_login(self.supervisor)

        response = self.client.post(
            reverse("tasks:progress", args=(task.pk,)),
            {"status": WorkTask.Status.COMPLETED, "remarks": "Work inspected."},
        )
        task.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(task.status, WorkTask.Status.COMPLETED)

        response = self.client.get(reverse("tasks:detail", args=(task.pk,)))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Update task progress")

    def test_farmer_can_cancel_open_task_but_not_completed_task(self):
        open_task = self.create_task()
        completed_task = self.create_task(status=WorkTask.Status.COMPLETED)
        self.client.force_login(self.farmer)

        self.assertEqual(
            self.client.post(
                reverse("tasks:cancel", args=(open_task.pk,))
            ).status_code,
            302,
        )
        open_task.refresh_from_db()
        self.assertEqual(open_task.status, WorkTask.Status.CANCELLED)
        self.client.post(reverse("tasks:cancel", args=(completed_task.pk,)))
        completed_task.refresh_from_db()
        self.assertEqual(completed_task.status, WorkTask.Status.COMPLETED)

    def test_overdue_summary_excludes_completed_and_cancelled_tasks(self):
        self.create_task(deadline=self.today - timedelta(days=1))
        self.create_task(
            deadline=self.today - timedelta(days=1),
            status=WorkTask.Status.COMPLETED,
        )
        self.create_task(
            deadline=self.today - timedelta(days=1),
            status=WorkTask.Status.CANCELLED,
        )
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("tasks:dashboard"), {"status": "overdue"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["task_summary"]["overdue"], 1)
        self.assertEqual(response.context["page_obj"].paginator.count, 1)
        self.assertContains(response, "Overdue")

    def test_worker_sees_only_own_task_and_assignment_details(self):
        task = self.create_task(workers=[self.worker, self.second_worker])
        TaskActivity.objects.create(
            task=task,
            actor=self.second_worker_user,
            event_type=TaskActivity.EventType.PROGRESS,
            remarks="Other worker private update.",
        )
        self.client.force_login(self.worker_user)

        response = self.client.get(reverse("tasks:detail", args=(task.pk,)))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Asha")
        self.assertNotContains(response, "Mina")
        self.assertNotContains(response, "Other worker private update.")
        self.assertContains(response, "Not recorded")
        self.assertEqual(
            self.client.get(
                reverse("tasks:detail", args=(self.create_task(
                    workers=[self.other_worker],
                    supervisor=self.other_supervisor,
                ).pk,))
            ).status_code,
            404,
        )

    def test_worker_can_send_progress_and_completion_request_without_changing_status(self):
        task = self.create_task()
        self.client.force_login(self.worker_user)

        response = self.client.post(
            reverse("tasks:worker_update", args=(task.pk,)),
            {"remarks": "Half of the assigned area is finished."},
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            task.activity.filter(event_type=TaskActivity.EventType.PROGRESS).exists()
        )

        response = self.client.post(
            reverse("tasks:completion_request", args=(task.pk,)),
            {"remarks": "The assigned work is ready for inspection."},
        )
        task.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(task.status, WorkTask.Status.PENDING)
        self.assertTrue(
            task.activity.filter(
                event_type=TaskActivity.EventType.COMPLETION_REQUESTED
            ).exists()
        )

    def test_attendance_display_uses_existing_record_without_creating_one(self):
        task = self.create_task(workers=[self.worker, self.second_worker])
        attendance = Attendance.objects.create(
            worker=self.worker,
            attendance_date=task.start_date,
            status=Attendance.Status.PRESENT,
            created_by=self.farmer,
        )
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("tasks:detail", args=(task.pk,)))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, attendance.get_status_display())
        self.assertContains(response, "Not recorded")
        self.assertEqual(
            Attendance.objects.filter(attendance_date=task.start_date).count(),
            1,
        )

    def test_task_progress_does_not_modify_attendance_or_salary_records(self):
        task = self.create_task()
        attendance = Attendance.objects.create(
            worker=self.worker,
            attendance_date=task.start_date,
            status=Attendance.Status.HALF_DAY,
            created_by=self.farmer,
        )
        salary_statement = SalaryStatement.objects.create(
            worker=self.worker,
            salary_month=task.start_date.replace(day=1),
            daily_wage=Decimal("700.00"),
            present_days=1,
            half_days=1,
            created_by=self.farmer,
        )
        expected_payable = salary_statement.payable_amount
        self.client.force_login(self.supervisor)

        response = self.client.post(
            reverse("tasks:progress", args=(task.pk,)),
            {"status": WorkTask.Status.IN_PROGRESS, "remarks": "Started work."},
        )

        self.assertEqual(response.status_code, 302)
        attendance.refresh_from_db()
        salary_statement.refresh_from_db()
        self.assertEqual(attendance.status, Attendance.Status.HALF_DAY)
        self.assertEqual(salary_statement.payable_amount, expected_payable)
        self.assertEqual(SalaryStatement.objects.count(), 1)

    def test_duplicate_worker_assignment_is_blocked_by_database_constraint(self):
        task = self.create_task()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                TaskAssignment.objects.create(task=task, worker=self.worker)

    def test_non_manager_cannot_create_edit_or_cancel_tasks(self):
        task = self.create_task()
        self.client.force_login(self.worker_user)
        self.assertEqual(
            self.client.get(reverse("tasks:create")).status_code,
            403,
        )
        for user in (self.worker_user, self.supervisor):
            with self.subTest(role=user.role):
                self.client.force_login(user)
                self.assertEqual(
                    self.client.get(
                        reverse("tasks:update", args=(task.pk,))
                    ).status_code,
                    403,
                )
                self.assertEqual(
                    self.client.post(
                        reverse("tasks:cancel", args=(task.pk,))
                    ).status_code,
                    403,
                )

    def test_supervisor_dashboard_contains_only_tasks_assigned_to_them(self):
        assigned_task = self.create_task()
        other_task = self.create_task(
            workers=[self.other_worker],
            supervisor=self.other_supervisor,
        )
        other_task.title = "Other supervisor task"
        other_task.save(update_fields=("title", "updated_at"))
        self.client.force_login(self.supervisor)

        response = self.client.get(reverse("tasks:dashboard"))

        self.assertContains(response, assigned_task.title)
        self.assertNotContains(response, other_task.title)
        self.assertEqual(response.context["task_summary"]["total"], 1)

