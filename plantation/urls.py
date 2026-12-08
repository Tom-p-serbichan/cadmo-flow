from django.urls import path

from . import views

app_name = "plantation"

urlpatterns = [
    path("", views.plantation_overview, name="overview"),
    path("plots/", views.plot_list, name="plot_list"),
    path("plots/add/", views.plot_create, name="plot_create"),
    path("plots/<int:pk>/", views.plot_detail, name="plot_detail"),
    path("plots/<int:pk>/edit/", views.plot_update, name="plot_update"),
    path("plots/<int:pk>/toggle/", views.plot_toggle_status, name="plot_toggle"),
    path("fertilizer/", views.fertilizer_list, name="fertilizer_list"),
    path(
        "fertilizer/add/",
        views.fertilizer_create,
        name="fertilizer_create",
    ),
    path(
        "fertilizer/<int:pk>/edit/",
        views.fertilizer_update,
        name="fertilizer_update",
    ),
    path("activities/", views.maintenance_list, name="maintenance_list"),
    path(
        "activities/add/",
        views.maintenance_create,
        name="maintenance_create",
    ),
    path(
        "activities/<int:pk>/edit/",
        views.maintenance_update,
        name="maintenance_update",
    ),
]
