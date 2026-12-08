from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse


User = get_user_model()


class RoleAuthenticationTests(TestCase):
    def create_user(self, username, role):
        return User.objects.create_user(
            username=username,
            password="Secure-test-password-2026",
            role=role,
        )

    def test_login_redirects_each_role_to_its_dashboard(self):
        role_dashboards = {
            User.Role.FARMER: "dashboard:farmer",
            User.Role.SUPERVISOR: "dashboard:supervisor",
            User.Role.WORKER: "dashboard:worker",
        }

        for index, (role, dashboard_name) in enumerate(role_dashboards.items()):
            username = f"user-{index}"
            self.create_user(username, role)

            response = self.client.post(
                reverse("accounts:login"),
                {"username": username, "password": "Secure-test-password-2026"},
            )

            self.assertRedirects(
                response,
                reverse(dashboard_name),
                fetch_redirect_response=False,
            )
            self.client.logout()

    def test_anonymous_dashboard_access_redirects_to_login(self):
        response = self.client.get(reverse("dashboard:farmer"))

        self.assertRedirects(
            response,
            f"{reverse('accounts:login')}?next={reverse('dashboard:farmer')}",
            fetch_redirect_response=False,
        )

    def test_other_roles_receive_forbidden_response(self):
        self.create_user("worker", User.Role.WORKER)
        self.client.login(username="worker", password="Secure-test-password-2026")

        response = self.client.get(reverse("dashboard:farmer"))

        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "isn't available to your account", status_code=403)

    def test_login_form_enforces_csrf_protection(self):
        client = Client(enforce_csrf_checks=True)
        response = client.get(reverse("accounts:login"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        self.assertEqual(
            client.post(
                reverse("accounts:login"),
                {"username": "worker", "password": "Secure-test-password-2026"},
            ).status_code,
            403,
        )

    def test_worker_can_only_open_the_worker_dashboard(self):
        self.create_user("worker", User.Role.WORKER)
        self.client.login(username="worker", password="Secure-test-password-2026")

        self.assertEqual(
            self.client.get(reverse("dashboard:worker")).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(reverse("dashboard:supervisor")).status_code,
            403,
        )

    def test_logout_uses_post_and_ends_the_session(self):
        self.create_user("farmer", User.Role.FARMER)
        self.client.login(username="farmer", password="Secure-test-password-2026")

        response = self.client.post(reverse("accounts:logout"))

        self.assertRedirects(
            response,
            reverse("accounts:login"),
            fetch_redirect_response=False,
        )
        self.assertRedirects(
            self.client.get(reverse("dashboard:farmer")),
            f"{reverse('accounts:login')}?next={reverse('dashboard:farmer')}",
            fetch_redirect_response=False,
        )

    def test_superuser_defaults_to_farmer_role_and_password_is_hashed(self):
        user = User.objects.create_superuser(
            username="plantation-admin",
            email="admin@example.com",
            password="Secure-test-password-2026",
        )

        self.assertEqual(user.role, User.Role.FARMER)
        self.assertNotEqual(user.password, "Secure-test-password-2026")
        self.assertTrue(user.check_password("Secure-test-password-2026"))


class CustomErrorPageTests(TestCase):
    @override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver"])
    def test_unknown_url_uses_custom_not_found_page(self):
        response = self.client.get("/not-a-real-page/")

        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "We couldn't find that page.", status_code=404)
