from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models


class CadmoUserManager(UserManager):
    def create_user(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault("role", User.Role.WORKER)
        return super().create_user(username, email, password, **extra_fields)

    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault("role", User.Role.FARMER)
        return super().create_superuser(username, email, password, **extra_fields)


class User(AbstractUser):
    class Role(models.TextChoices):
        FARMER = "farmer", "Farmer"
        SUPERVISOR = "supervisor", "Supervisor"
        WORKER = "worker", "Worker"

    role = models.CharField(max_length=20, choices=Role.choices, default=Role.WORKER)

    objects = CadmoUserManager()

    def __str__(self):
        return f"{self.get_username()} ({self.get_role_display()})"
