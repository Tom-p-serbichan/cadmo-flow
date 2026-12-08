from django.urls import path

from . import views

app_name = "workers"

urlpatterns = [
    path("", views.worker_list, name="list"),
    path("add/", views.worker_create, name="create"),
    path("<int:pk>/", views.worker_detail, name="detail"),
    path("<int:pk>/edit/", views.worker_update, name="update"),
    path("<int:pk>/status/", views.worker_toggle_status, name="toggle_status"),
    path("<int:pk>/photo/", views.worker_photo, name="photo"),
]
