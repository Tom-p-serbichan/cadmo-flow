from django.urls import path

from .views import LoginView, LogoutView, access_denied, role_redirect

app_name = "accounts"

urlpatterns = [
    path("login/", LoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("access-denied/", access_denied, name="access_denied"),
    path("redirect/", role_redirect, name="role_redirect"),
]
