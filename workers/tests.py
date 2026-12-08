from datetime import date
from decimal import Decimal
from io import BytesIO
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .models import Worker


User = get_user_model()


class WorkerManagementTests(TestCase):
    def setUp(self):
        self.farmer = User.objects.create_user(
            username="farmer",
            password="Secure-test-password-2026",
            role=User.Role.FARMER,
        )
        self.supervisor = User.objects.create_user(
            username="supervisor",
            first_name="Sam",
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
            address="Plantation road",
            joining_date=date(2026, 1, 5),
            daily_wage="750.00",
            assigned_supervisor=self.supervisor,
        )
        self.other_worker_user = User.objects.create_user(
            username="worker-two",
            password="Secure-test-password-2026",
            role=User.Role.WORKER,
        )
        self.other_worker = Worker.objects.create(
            user=self.other_worker_user,
            phone_number="9876543211",
            joining_date=date(2026, 2, 1),
            daily_wage="800.00",
            assigned_supervisor=self.other_supervisor,
        )

    def test_farmer_can_create_worker_account_and_profile(self):
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("workers:create"),
            {
                "username": "new-worker",
                "first_name": "Mina",
                "last_name": "Das",
                "email": "mina@example.com",
                "password1": "Strong-test-password-2026",
                "password2": "Strong-test-password-2026",
                "phone_number": "9876500000",
                "address": "North plot",
                "joining_date": "2026-03-01",
                "daily_wage": "725.50",
                "employment_status": Worker.EmploymentStatus.ACTIVE,
                "assigned_supervisor": str(self.supervisor.pk),
            },
        )

        self.assertEqual(response.status_code, 302)
        created_user = User.objects.get(username="new-worker")
        created_worker = Worker.objects.get(user=created_user)
        self.assertEqual(created_user.role, User.Role.WORKER)
        self.assertTrue(created_user.check_password("Strong-test-password-2026"))
        self.assertEqual(created_worker.daily_wage, Decimal("725.50"))
        self.assertEqual(created_worker.assigned_supervisor, self.supervisor)
        self.assertRedirects(
            response,
            reverse("workers:detail", args=(created_worker.pk,)),
            fetch_redirect_response=False,
        )

    def test_non_farmer_cannot_create_or_edit_workers(self):
        for user in (self.supervisor, self.worker_user):
            with self.subTest(role=user.role):
                self.client.force_login(user)
                self.assertEqual(
                    self.client.get(reverse("workers:create")).status_code,
                    403,
                )
                self.assertEqual(
                    self.client.get(
                        reverse("workers:update", args=(self.worker.pk,))
                    ).status_code,
                    403,
                )

    def test_supervisor_can_only_list_and_view_assigned_workers(self):
        self.client.force_login(self.supervisor)

        listing = self.client.get(reverse("workers:list"))
        self.assertEqual(listing.status_code, 200)
        self.assertContains(listing, "worker-one")
        self.assertNotContains(listing, "worker-two")
        self.assertEqual(
            self.client.get(
                reverse("workers:detail", args=(self.other_worker.pk,))
            ).status_code,
            404,
        )

    def test_worker_can_only_view_their_own_profile(self):
        self.client.force_login(self.worker_user)

        self.assertRedirects(
            self.client.get(reverse("workers:list")),
            reverse("workers:detail", args=(self.worker.pk,)),
            fetch_redirect_response=False,
        )
        self.assertEqual(
            self.client.get(reverse("workers:detail", args=(self.worker.pk,))).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                reverse("workers:detail", args=(self.other_worker.pk,))
            ).status_code,
            404,
        )

    def test_profile_hides_daily_wage_from_supervisor(self):
        self.client.force_login(self.supervisor)
        response = self.client.get(
            reverse("workers:detail", args=(self.worker.pk,))
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "750.00")

    def test_farmer_can_filter_workers_and_search_worker_id(self):
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("workers:list"),
            {"search": self.worker.worker_id.lower(), "status": "active"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "worker-one")
        self.assertNotContains(response, "worker-two")

    def test_farmer_can_deactivate_and_reactivate_worker_account(self):
        self.client.force_login(self.farmer)
        toggle_url = reverse("workers:toggle_status", args=(self.worker.pk,))

        response = self.client.post(toggle_url)
        self.worker.refresh_from_db()
        self.worker_user.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.worker.employment_status, Worker.EmploymentStatus.INACTIVE)
        self.assertFalse(self.worker_user.is_active)

        response = self.client.post(toggle_url)
        self.worker.refresh_from_db()
        self.worker_user.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.worker.employment_status, Worker.EmploymentStatus.ACTIVE)
        self.assertTrue(self.worker_user.is_active)

    def test_only_farmer_can_change_worker_status(self):
        self.client.force_login(self.supervisor)

        response = self.client.post(
            reverse("workers:toggle_status", args=(self.worker.pk,))
        )

        self.assertEqual(response.status_code, 403)
        self.worker.refresh_from_db()
        self.assertEqual(self.worker.employment_status, Worker.EmploymentStatus.ACTIVE)

    def test_invalid_wage_is_rejected(self):
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("workers:create"),
            {
                "username": "negative-wage",
                "first_name": "Invalid",
                "last_name": "Wage",
                "password1": "Strong-test-password-2026",
                "password2": "Strong-test-password-2026",
                "phone_number": "9876500001",
                "joining_date": "2026-03-01",
                "daily_wage": "-20",
                "employment_status": Worker.EmploymentStatus.ACTIVE,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username="negative-wage").exists())

    def test_worker_photo_is_served_only_to_authorized_users(self):
        image_buffer = BytesIO()
        Image.new("RGB", (2, 2), color="green").save(image_buffer, format="PNG")
        upload = SimpleUploadedFile(
            "worker.png",
            image_buffer.getvalue(),
            content_type="image/png",
        )
        with TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                self.worker.profile_photo = upload
                self.worker.save(update_fields=("profile_photo", "updated_at"))
                photo_url = reverse("workers:photo", args=(self.worker.pk,))

                self.client.force_login(self.supervisor)
                photo_response = self.client.get(photo_url)
                self.assertEqual(photo_response.status_code, 200)
                photo_response.close()

                self.client.force_login(self.other_supervisor)
                self.assertEqual(self.client.get(photo_url).status_code, 404)

