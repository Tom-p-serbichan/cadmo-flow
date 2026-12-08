from django.urls import path

from . import views

app_name = "dashboard"

urlpatterns = [
    path("farmer/", views.farmer_dashboard, name="farmer"),
    path("supervisor/", views.supervisor_dashboard, name="supervisor"),
    path("worker/", views.worker_dashboard, name="worker"),
]
