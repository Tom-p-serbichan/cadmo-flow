from django.contrib import admin
from django.shortcuts import render
from django.urls import include, path

from accounts.views import role_redirect


def page_not_found(request, exception):
    return render(request, "errors/404.html", status=404)


def permission_denied(request, exception=None):
    return render(request, "errors/403.html", status=403)


handler403 = permission_denied
handler404 = page_not_found

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", role_redirect, name="home"),
    path("", include("accounts.urls")),
    path("dashboard/", include("dashboard.urls")),
    path("workers/", include("workers.urls")),
    path("attendance/", include("attendance.urls")),
    path("tasks/", include("tasks.urls")),
    path("plantation/", include("plantation.urls")),
    path("harvest/", include("harvest.urls")),
    path("drying/", include("drying.urls")),
    path("finance/", include("finance.urls")),
    path("reports/", include("reports.urls")),
]
