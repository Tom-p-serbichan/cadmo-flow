from django.urls import path

from . import views

app_name = "tasks"

urlpatterns = [
    path("", views.task_dashboard, name="dashboard"),
    path("add/", views.task_create, name="create"),
    path("<int:task_id>/", views.task_detail, name="detail"),
    path("<int:task_id>/edit/", views.task_update, name="update"),
    path("<int:task_id>/progress/", views.task_progress, name="progress"),
    path("<int:task_id>/worker-update/", views.task_worker_update, name="worker_update"),
    path(
        "<int:task_id>/completion-request/",
        views.task_completion_request,
        name="completion_request",
    ),
    path("<int:task_id>/cancel/", views.task_cancel, name="cancel"),
]
