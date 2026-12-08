from django.urls import path

from . import views

app_name = "harvest"

urlpatterns = [
    path("", views.harvest_dashboard, name="dashboard"),
    path("records/", views.harvest_list, name="list"),
    path("records/add/", views.harvest_create, name="create"),
    path("records/<int:pk>/", views.harvest_detail, name="detail"),
    path("records/<int:pk>/edit/", views.harvest_update, name="update"),
    path("records/<int:pk>/delete/", views.harvest_delete, name="delete"),
]
