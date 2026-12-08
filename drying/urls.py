from django.urls import path

from . import views

app_name = "drying"

urlpatterns = [
    path("", views.drying_dashboard, name="dashboard"),
    path("batches/", views.drying_history, name="history"),
    path("batches/add/", views.drying_create, name="create"),
    path("batches/<int:pk>/", views.drying_detail, name="detail"),
    path("batches/<int:pk>/edit/", views.drying_update, name="update"),
    path("batches/<int:pk>/delete/", views.drying_delete, name="delete"),
    path("stock/", views.drying_stock, name="stock"),
]
