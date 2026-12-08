from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from workers.models import Worker

from .models import Attendance


User = get_user_model()


class AttendanceManagementTests(TestCase):
    def setUp(self):
        self.farmer = User.objects.create_user(
            username="farmer",
            password="Secure-test-password-2026",
            role=User.Role.FARMER,
        )
        self.supervisor = User.objects.create_user(
            username="supervisor",
            password="Secure-test-password-2026",
            role=User.Role.SUPERVISOR,
        )
        self.other_supervisor = User.objects.create_user(
            username="other-supervisor",
            password="Secure-test-password-2026",
            role=User.Role.SUPERVISOR,
        )
        self.worker_user = User.objects.create_user(
            username="worker-one",
            first_name="Asha",
            last_name="Rai",
            password="Secure-test-password-2026",
            role=User.Role.WORKER,
        )
        self.worker = Worker.objects.create(
            user=self.worker_user,
            phone_number="9876543210",
            daily_wage="750.00",
            assigned_supervisor=self.supervisor,
        )
        self.second_worker_user = User.objects.create_user(
            username="worker-two",
            first_name="Dev",
            last_name="Kumar",
            password="Secure-test-password-2026",
            role=User.Role.WORKER,
        )
        self.second_worker = Worker.objects.create(
            user=self.second_worker_user,
            phone_number="9876543211",
            daily_wage="800.00",
            assigned_supervisor=self.supervisor,
        )
        self.other_worker_user = User.objects.create_user(
            username="worker-three",
            password="Secure-test-password-2026",
            role=User.Role.WORKER,
        )
        self.other_worker = Worker.objects.create(
            user=self.other_worker_user,
            phone_number="9876543212",
            daily_wage="850.00",
            assigned_supervisor=self.other_supervisor,
        )
        self.work_date = date(2026, 3, 12)

    def mark_payload(self, workers=None, statuses=None, attendance_date=None):
        workers = workers or [self.worker, self.second_worker, self.other_worker]
        statuses = statuses or [Attendance.Status.PRESENT] * len(workers)
        payload = {
            "attendance_date": (attendance_date or self.work_date).isoformat(),
            "entries-TOTAL_FORMS": str(len(workers)),
            "entries-INITIAL_FORMS": str(len(workers)),
            "entries-MIN_NUM_FORMS": "0",
            "entries-MAX_NUM_FORMS": "1000",
        }
        for index, (worker, status) in enumerate(zip(workers, statuses)):
            payload[f"entries-{index}-worker_id"] = str(worker.pk)
            payload[f"entries-{index}-status"] = status
            payload[f"entries-{index}-remarks"] = f"Row {index}"
        return payload

    def create_record(self, worker, status, attendance_date=None, created_by=None):
        return Attendance.objects.create(
            worker=worker,
            attendance_date=attendance_date or self.work_date,
            status=status,
            remarks="Recorded",
            created_by=created_by or self.farmer,
        )

    def test_farmer_can_mark_multiple_workers_for_one_date(self):
        self.client.force_login(self.farmer)
        statuses = [
            Attendance.Status.PRESENT,
            Attendance.Status.HALF_DAY,
            Attendance.Status.ABSENT,
        ]

        response = self.client.post(
            reverse("attendance:mark"),
            self.mark_payload(statuses=statuses),
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            Attendance.objects.filter(attendance_date=self.work_date).count(),
            3,
        )
        self.assertEqual(
            Attendance.objects.get(worker=self.worker).status,
            Attendance.Status.PRESENT,
        )
        self.assertEqual(
            Attendance.objects.get(worker=self.second_worker).status,
            Attendance.Status.HALF_DAY,
        )
        self.assertEqual(
            Attendance.objects.get(worker=self.other_worker).status,
            Attendance.Status.ABSENT,
        )
        self.assertEqual(
            Attendance.objects.get(worker=self.worker).created_by,
            self.farmer,
        )

    def test_reposting_updates_existing_records_without_duplicates(self):
        self.client.force_login(self.farmer)
        first_response = self.client.post(
            reverse("attendance:mark"),
            self.mark_payload(),
        )
        self.assertEqual(first_response.status_code, 302)
        original_created_by = Attendance.objects.get(worker=self.worker).created_by

        update_response = self.client.post(
            reverse("attendance:mark"),
            self.mark_payload(
                statuses=[
                    Attendance.Status.ABSENT,
                    Attendance.Status.HALF_DAY,
                    Attendance.Status.PRESENT,
                ]
            ),
        )

        self.assertEqual(update_response.status_code, 302)
        self.assertEqual(
            Attendance.objects.filter(attendance_date=self.work_date).count(),
            3,
        )
        updated_record = Attendance.objects.get(worker=self.worker)
        self.assertEqual(updated_record.status, Attendance.Status.ABSENT)
        self.assertEqual(updated_record.created_by, original_created_by)

    def test_database_constraint_prevents_duplicate_worker_date(self):
        self.create_record(self.worker, Attendance.Status.PRESENT)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_record(self.worker, Attendance.Status.ABSENT)

    def test_working_day_values_for_each_attendance_status(self):
        expected = {
            Attendance.Status.PRESENT: Decimal("1"),
            Attendance.Status.HALF_DAY: Decimal("0.5"),
            Attendance.Status.ABSENT: Decimal("0"),
        }

        for status, working_days in expected.items():
            with self.subTest(status=status):
                record = Attendance(
                    worker=self.worker,
                    attendance_date=self.work_date,
                    status=status,
                    created_by=self.farmer,
                )
                self.assertEqual(record.working_days, working_days)

    def test_attendance_dashboard_uses_database_totals(self):
        today = timezone.localdate()
        self.create_record(
            self.worker,
            Attendance.Status.PRESENT,
            attendance_date=today,
        )
        self.create_record(
            self.second_worker,
            Attendance.Status.HALF_DAY,
            attendance_date=today,
        )
        self.create_record(
            self.other_worker,
            Attendance.Status.ABSENT,
            attendance_date=today,
        )
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("attendance:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_active_workers"], 3)
        self.assertEqual(response.context["present_today"], 1)
        self.assertEqual(response.context["half_day_today"], 1)
        self.assertEqual(response.context["absent_today"], 1)

    def test_supervisor_dashboard_counts_only_assigned_workers(self):
        today = timezone.localdate()
        self.create_record(
            self.worker,
            Attendance.Status.PRESENT,
            attendance_date=today,
        )
        self.create_record(
            self.other_worker,
            Attendance.Status.ABSENT,
            attendance_date=today,
        )
        self.client.force_login(self.supervisor)

        response = self.client.get(reverse("attendance:dashboard"))

        self.assertEqual(response.context["total_active_workers"], 2)
        self.assertEqual(response.context["present_today"], 1)
        self.assertEqual(response.context["absent_today"], 0)

    def test_mark_page_lists_only_active_workers_in_role_scope(self):
        self.client.force_login(self.supervisor)

        response = self.client.get(reverse("attendance:mark"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Asha Rai")
        self.assertContains(response, "Dev Kumar")
        self.assertNotContains(response, "worker-three")

    def test_farmer_can_view_and_edit_attendance(self):
        record = self.create_record(self.worker, Attendance.Status.PRESENT)
        self.client.force_login(self.farmer)

        history = self.client.get(reverse("attendance:history"))
        edit = self.client.post(
            reverse("attendance:edit", args=(record.pk,)),
            {"status": Attendance.Status.HALF_DAY, "remarks": "Updated by farmer"},
        )

        self.assertEqual(history.status_code, 200)
        self.assertContains(history, "Asha Rai")
        self.assertEqual(edit.status_code, 302)
        record.refresh_from_db()
        self.assertEqual(record.status, Attendance.Status.HALF_DAY)
        self.assertEqual(record.remarks, "Updated by farmer")

    def test_farmer_can_delete_after_confirmation_page(self):
        record = self.create_record(self.worker, Attendance.Status.PRESENT)
        self.client.force_login(self.farmer)

        confirmation = self.client.get(
            reverse("attendance:delete", args=(record.pk,))
        )
        response = self.client.post(
            reverse("attendance:delete", args=(record.pk,))
        )

        self.assertEqual(confirmation.status_code, 200)
        self.assertContains(confirmation, "Delete this attendance record?")
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Attendance.objects.filter(pk=record.pk).exists())

    def test_supervisor_can_mark_and_edit_only_assigned_workers(self):
        self.client.force_login(self.supervisor)

        mark_response = self.client.post(
            reverse("attendance:mark"),
            self.mark_payload(workers=[self.worker, self.second_worker]),
        )
        own_record = Attendance.objects.get(worker=self.worker)
        edit_response = self.client.post(
            reverse("attendance:edit", args=(own_record.pk,)),
            {"status": Attendance.Status.ABSENT, "remarks": "Supervisor update"},
        )

        self.assertEqual(mark_response.status_code, 302)
        self.assertEqual(edit_response.status_code, 302)
        own_record.refresh_from_db()
        self.assertEqual(own_record.status, Attendance.Status.ABSENT)
        self.assertEqual(
            self.client.get(
                reverse("attendance:edit", args=(self.create_record(
                    self.other_worker, Attendance.Status.PRESENT
                ).pk,))
            ).status_code,
            404,
        )

    def test_supervisor_cannot_submit_an_unassigned_worker(self):
        self.client.force_login(self.supervisor)
        payload = self.mark_payload(workers=[self.worker])
        payload["entries-0-worker_id"] = str(self.other_worker.pk)

        response = self.client.post(reverse("attendance:mark"), payload)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Attendance.objects.exists())

    def test_supervisor_cannot_delete_attendance(self):
        record = self.create_record(self.worker, Attendance.Status.PRESENT)
        self.client.force_login(self.supervisor)

        response = self.client.post(
            reverse("attendance:delete", args=(record.pk,))
        )

        self.assertEqual(response.status_code, 403)
        self.assertTrue(Attendance.objects.filter(pk=record.pk).exists())

    def test_worker_can_view_only_personal_attendance(self):
        own_record = self.create_record(self.worker, Attendance.Status.PRESENT)
        other_record = self.create_record(
            self.other_worker,
            Attendance.Status.ABSENT,
            attendance_date=date(2026, 3, 13),
        )
        self.client.force_login(self.worker_user)

        history = self.client.get(reverse("attendance:history"))
        own_history = self.client.get(
            reverse("attendance:worker_history", args=(self.worker.pk,))
        )
        private_history = self.client.get(
            reverse("attendance:worker_history", args=(self.other_worker.pk,))
        )

        self.assertEqual(history.status_code, 200)
        self.assertContains(history, "Asha Rai")
        self.assertNotContains(history, "worker-three")
        self.assertEqual(own_history.status_code, 200)
        self.assertEqual(private_history.status_code, 404)
        self.assertNotEqual(own_record.pk, other_record.pk)

    def test_worker_cannot_mark_edit_or_delete_attendance(self):
        record = self.create_record(self.worker, Attendance.Status.PRESENT)
        self.client.force_login(self.worker_user)

        mark = self.client.get(reverse("attendance:mark"))
        edit = self.client.get(reverse("attendance:edit", args=(record.pk,)))
        delete = self.client.post(reverse("attendance:delete", args=(record.pk,)))

        self.assertEqual(mark.status_code, 403)
        self.assertEqual(edit.status_code, 403)
        self.assertEqual(delete.status_code, 403)

    def test_monthly_report_totals_present_half_and_absent_days(self):
        self.create_record(self.worker, Attendance.Status.PRESENT)
        self.create_record(
            self.worker,
            Attendance.Status.PRESENT,
            attendance_date=date(2026, 3, 13),
        )
        self.create_record(
            self.worker,
            Attendance.Status.HALF_DAY,
            attendance_date=date(2026, 3, 14),
        )
        self.create_record(
            self.worker,
            Attendance.Status.ABSENT,
            attendance_date=date(2026, 3, 15),
        )
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("attendance:monthly_report"),
            {"worker": self.worker.pk, "month": "2026-03"},
        )

        self.assertEqual(response.status_code, 200)
        report = response.context["report"]
        self.assertEqual(report["present"], 2)
        self.assertEqual(report["half_day"], 1)
        self.assertEqual(report["absent"], 1)
        self.assertEqual(report["working_days"], Decimal("2.5"))

    def test_monthly_report_is_farmer_only(self):
        self.client.force_login(self.supervisor)

        response = self.client.get(reverse("attendance:monthly_report"))

        self.assertEqual(response.status_code, 403)

    def test_invalid_bulk_form_does_not_create_records(self):
        self.client.force_login(self.farmer)
        payload = self.mark_payload()
        payload["entries-0-status"] = "not-a-status"

        response = self.client.post(reverse("attendance:mark"), payload)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Attendance.objects.exists())

    def test_invalid_attendance_date_does_not_create_records(self):
        self.client.force_login(self.farmer)
        payload = self.mark_payload()
        payload["attendance_date"] = "not-a-date"

        response = self.client.post(reverse("attendance:mark"), payload)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["date_form"].errors)
        self.assertFalse(Attendance.objects.exists())

    def test_attendance_history_filters_by_date_worker_status_and_month(self):
        matching = self.create_record(
            self.worker,
            Attendance.Status.PRESENT,
            attendance_date=date(2026, 3, 12),
        )
        self.create_record(
            self.worker,
            Attendance.Status.ABSENT,
            attendance_date=date(2026, 4, 12),
        )
        self.create_record(
            self.second_worker,
            Attendance.Status.PRESENT,
            attendance_date=date(2026, 3, 12),
        )
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("attendance:history"),
            {
                "date": "2026-03-12",
                "month": "2026-03",
                "worker": self.worker.pk,
                "status": Attendance.Status.PRESENT,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["page_obj"].object_list), [matching])

