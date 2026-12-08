from django.urls import path

from . import views

app_name = "attendance"

urlpatterns = [
    path("", views.attendance_dashboard, name="dashboard"),
    path("mark/", views.mark_attendance, name="mark"),
    path("history/", views.attendance_history, name="history"),
    path("workers/", views.worker_history_index, name="workers"),
    path(
        "workers/<int:worker_id>/",
        views.worker_attendance_history,
        name="worker_history",
    ),
    path("monthly-report/", views.monthly_attendance_report, name="monthly_report"),
    path("<int:attendance_id>/edit/", views.edit_attendance, name="edit"),
    path("<int:attendance_id>/delete/", views.delete_attendance, name="delete"),
]
