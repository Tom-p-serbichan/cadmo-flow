from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse

from .models import User

DASHBOARD_URLS = {
    User.Role.FARMER: "dashboard:farmer",
    User.Role.SUPERVISOR: "dashboard:supervisor",
    User.Role.WORKER: "dashboard:worker",
}


class LoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    redirect_authenticated_user = True

    def get_default_redirect_url(self):
        return get_dashboard_url(self.request.user)


class LogoutView(auth_views.LogoutView):
    pass


def get_dashboard_url(user):
    dashboard_name = DASHBOARD_URLS.get(user.role)
    if dashboard_name is None:
        return reverse("accounts:access_denied")
    return reverse(dashboard_name)


@login_required
def role_redirect(request):
    return redirect(get_dashboard_url(request.user))


def access_denied(request):
    return render(request, "errors/403.html", status=403)
