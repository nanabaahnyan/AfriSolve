"""Admin dashboard CRUD for Problems (item 1).

Soft-delete only; blocked outright for a problem with an active/in-progress
team attached (status == 'assigned') unless the admin explicitly confirms.
"""

from django.contrib import messages
from django.shortcuts import render, redirect, get_object_or_404
from django.core.paginator import Paginator

from AfriSolve.mixins import admin_required
from .models import Problem
from .forms import ProblemAdminForm, CATEGORY_CHOICES


@admin_required
def problem_admin_list_view(request):
    problems = Problem.objects.filter(is_deleted=False).select_related('poster').order_by('-created_at')

    q = request.GET.get('q', '').strip()
    status = request.GET.get('status', '')
    category = request.GET.get('category', '')
    poster = request.GET.get('poster', '').strip()
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')

    if q:
        problems = problems.filter(title__icontains=q)
    if status in dict(Problem.STATUS_CHOICES):
        problems = problems.filter(status=status)
    if category:
        problems = problems.filter(category=category)
    if poster:
        problems = problems.filter(poster__username__icontains=poster)
    if date_from:
        problems = problems.filter(created_at__date__gte=date_from)
    if date_to:
        problems = problems.filter(created_at__date__lte=date_to)

    paginator = Paginator(problems, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(request, "problems/admin_list.html", {
        "page_obj": page_obj,
        "status_choices": Problem.STATUS_CHOICES,
        "category_choices": CATEGORY_CHOICES,
        "q": q, "status": status, "category": category, "poster": poster,
        "date_from": date_from, "date_to": date_to,
    })


@admin_required
def problem_admin_create_view(request):
    if request.method == "POST":
        form = ProblemAdminForm(request.POST)
        if form.is_valid():
            problem = form.save()
            messages.success(request, f"Problem '{problem.title}' was created.")
            return redirect("problems:problem_admin_list")
        messages.error(request, "Please fix the errors below.")
    else:
        form = ProblemAdminForm()
    return render(request, "problems/admin_form.html", {"form": form, "mode": "create"})


@admin_required
def problem_admin_update_view(request, pk):
    target = get_object_or_404(Problem, pk=pk, is_deleted=False)
    if request.method == "POST":
        form = ProblemAdminForm(request.POST, instance=target)
        if form.is_valid():
            form.save()
            messages.success(request, f"Problem '{target.title}' was updated.")
            return redirect("problems:problem_admin_list")
        messages.error(request, "Please fix the errors below.")
    else:
        form = ProblemAdminForm(instance=target)
    return render(request, "problems/admin_form.html", {"form": form, "mode": "update", "target": target})


@admin_required
def problem_admin_delete_view(request, pk):
    target = get_object_or_404(Problem, pk=pk, is_deleted=False)
    is_active_project = target.status == 'assigned'

    if request.method == "POST":
        confirmed = request.POST.get('confirm_disrupt') == 'on'
        if is_active_project and not confirmed:
            messages.error(
                request,
                "This problem has an active team/developer assigned. "
                "Check the confirmation box to proceed anyway.",
            )
            return render(request, "problems/admin_delete_confirm.html", {
                "target": target, "is_active_project": is_active_project,
            })

        target.is_deleted = True
        target.save()
        messages.success(request, f"Problem '{target.title}' was deleted (soft-delete).")
        return redirect("problems:problem_admin_list")

    return render(request, "problems/admin_delete_confirm.html", {
        "target": target, "is_active_project": is_active_project,
    })
