import mimetypes

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render

from accounts.models import User
from dashboard.decorators import role_required
from tasks.models import WorkTask

from .forms import WorkerAccountForm, WorkerFilterForm, WorkerProfileForm
from .models import Worker


def _access_denied(request):
    return render(request, "errors/403.html", status=403)


def _visible_workers_for(user):
    workers = Worker.objects.select_related("user", "assigned_supervisor")
    if user.role == User.Role.FARMER:
        return workers
    if user.role == User.Role.SUPERVISOR:
        return workers.filter(assigned_supervisor=user)
    if user.role == User.Role.WORKER:
        return workers.filter(user=user)
    return workers.none()


def _get_visible_worker(request, pk):
    if request.user.role not in (
        User.Role.FARMER,
        User.Role.SUPERVISOR,
        User.Role.WORKER,
    ):
        return None
    return get_object_or_404(_visible_workers_for(request.user), pk=pk)


@login_required
def worker_list(request):
    if request.user.role == User.Role.WORKER:
        worker = get_object_or_404(Worker, user=request.user)
        return redirect("workers:detail", pk=worker.pk)

    if request.user.role not in (User.Role.FARMER, User.Role.SUPERVISOR):
        return _access_denied(request)

    filters = WorkerFilterForm(request.GET)
    workers = _visible_workers_for(request.user)
    if filters.is_valid():
        search = filters.cleaned_data["search"].strip()
        status = filters.cleaned_data["status"]
        if status:
            workers = workers.filter(employment_status=status)
        if search:
            search_query = (
                Q(user__username__icontains=search)
                | Q(user__first_name__icontains=search)
                | Q(user__last_name__icontains=search)
                | Q(user__email__icontains=search)
                | Q(phone_number__icontains=search)
            )
            worker_code = search.upper()
            if worker_code.startswith("WRK-"):
                worker_code = worker_code[4:]
            if worker_code.isdigit():
                search_query |= Q(pk=int(worker_code))
            workers = workers.filter(search_query)

    page_obj = Paginator(workers, 20).get_page(request.GET.get("page"))
    return render(
        request,
        "workers/worker_list.html",
        {
            "filters": filters,
            "page_obj": page_obj,
            "total_workers": workers.count(),
            "can_manage_workers": request.user.role == User.Role.FARMER,
        },
    )


@role_required(User.Role.FARMER)
def worker_create(request):
    if request.method == "POST":
        account_form = WorkerAccountForm(request.POST)
        profile_form = WorkerProfileForm(request.POST, request.FILES)
        if account_form.is_valid() and profile_form.is_valid():
            with transaction.atomic():
                user = account_form.save(commit=False)
                user.role = User.Role.WORKER
                user.is_staff = False
                user.is_superuser = False
                user.save()

                profile_form.instance.user = user
                worker = profile_form.save(commit=False)
                user.save(update_fields=("first_name", "last_name", "email", "is_active"))
                worker.full_clean()
                worker.save()
            return redirect("workers:detail", pk=worker.pk)
    else:
        account_form = WorkerAccountForm()
        profile_form = WorkerProfileForm()

    return render(
        request,
        "workers/worker_form.html",
        {
            "account_form": account_form,
            "profile_form": profile_form,
            "is_create": True,
        },
    )


def worker_detail(request, pk):
    if not request.user.is_authenticated:
        from django.contrib.auth.views import redirect_to_login
        from django.urls import reverse

        return redirect_to_login(request.get_full_path(), reverse("accounts:login"))

    worker = _get_visible_worker(request, pk)
    if worker is None:
        return _access_denied(request)
    return render(
        request,
        "workers/worker_detail.html",
        {
            "worker": worker,
            "work_tasks": WorkTask.objects.filter(
                assignments__worker=worker
            ).order_by("-start_date", "-created_at")[:8],
            "can_manage_workers": request.user.role == User.Role.FARMER,
        },
    )


@role_required(User.Role.FARMER)
def worker_update(request, pk):
    worker = get_object_or_404(Worker.objects.select_related("user"), pk=pk)
    if request.method == "POST":
        form = WorkerProfileForm(request.POST, request.FILES, instance=worker)
        if form.is_valid():
            form.save()
            return redirect("workers:detail", pk=worker.pk)
    else:
        form = WorkerProfileForm(instance=worker)
    return render(
        request,
        "workers/worker_form.html",
        {
            "profile_form": form,
            "is_create": False,
            "worker": worker,
        },
    )


@role_required(User.Role.FARMER)
def worker_toggle_status(request, pk):
    if request.method != "POST":
        return _access_denied(request)

    worker = get_object_or_404(Worker.objects.select_related("user"), pk=pk)
    with transaction.atomic():
        if worker.employment_status == Worker.EmploymentStatus.ACTIVE:
            worker.employment_status = Worker.EmploymentStatus.INACTIVE
            worker.user.is_active = False
        else:
            worker.employment_status = Worker.EmploymentStatus.ACTIVE
            worker.user.is_active = True
        worker.save(update_fields=("employment_status", "updated_at"))
        worker.user.save(update_fields=("is_active",))
    return redirect("workers:detail", pk=worker.pk)


def worker_photo(request, pk):
    if not request.user.is_authenticated:
        from django.contrib.auth.views import redirect_to_login
        from django.urls import reverse

        return redirect_to_login(request.get_full_path(), reverse("accounts:login"))

    worker = _get_visible_worker(request, pk)
    if worker is None:
        return _access_denied(request)
    if not worker.profile_photo:
        raise Http404("This worker has no profile photo.")

    content_type, _ = mimetypes.guess_type(worker.profile_photo.name)
    response = FileResponse(
        worker.profile_photo.open("rb"),
        content_type=content_type or "application/octet-stream",
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response
