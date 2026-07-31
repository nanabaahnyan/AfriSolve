"""Admin dashboard CRUD for Users (item 1).

Soft-delete only: deleting a user sets is_deleted=True (and is_active=False)
rather than removing the row, since problems/teams/escrows keep FKs to them.
"""

from django.contrib import messages
from django.shortcuts import render, redirect, get_object_or_404
from django.core.paginator import Paginator

from AfriSolve.mixins import admin_required
from .models import CustomUser
from .forms import UserAdminCreateForm, UserAdminUpdateForm


@admin_required
def user_admin_list_view(request):
    users = CustomUser.objects.filter(is_deleted=False).order_by('-date_joined')

    q = request.GET.get('q', '').strip()
    role = request.GET.get('role', '')
    verification = request.GET.get('verification', '')
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')

    if q:
        from django.db.models import Q
        users = users.filter(
            Q(username__icontains=q) | Q(email__icontains=q) |
            Q(first_name__icontains=q) | Q(last_name__icontains=q)
        )
    if role in dict(CustomUser.ROLE_CHOICES):
        users = users.filter(role=role)
    if verification in dict(CustomUser.VERIFICATION_STATUS_CHOICES):
        users = users.filter(verification_status=verification)
    if date_from:
        users = users.filter(date_joined__date__gte=date_from)
    if date_to:
        users = users.filter(date_joined__date__lte=date_to)

    paginator = Paginator(users, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(request, "users/admin_list.html", {
        "page_obj": page_obj,
        "role_choices": CustomUser.ROLE_CHOICES,
        "verification_choices": CustomUser.VERIFICATION_STATUS_CHOICES,
        "q": q, "role": role, "verification": verification,
        "date_from": date_from, "date_to": date_to,
    })


@admin_required
def user_admin_create_view(request):
    if request.method == "POST":
        form = UserAdminCreateForm(request.POST)
        if form.is_valid():
            user = form.save()
            messages.success(request, f"User '{user.username}' was created.")
            return redirect("user_admin_list")
        messages.error(request, "Please fix the errors below.")
    else:
        form = UserAdminCreateForm()
    return render(request, "users/admin_form.html", {"form": form, "mode": "create"})


@admin_required
def user_admin_update_view(request, pk):
    target = get_object_or_404(CustomUser, pk=pk, is_deleted=False)
    if request.method == "POST":
        form = UserAdminUpdateForm(request.POST, instance=target)
        if form.is_valid():
            form.save()
            messages.success(request, f"User '{target.username}' was updated.")
            return redirect("user_admin_list")
        messages.error(request, "Please fix the errors below.")
    else:
        form = UserAdminUpdateForm(instance=target)
    return render(request, "users/admin_form.html", {"form": form, "mode": "update", "target": target})


@admin_required
def user_admin_delete_view(request, pk):
    target = get_object_or_404(CustomUser, pk=pk, is_deleted=False)

    if request.method == "POST":
        target.is_deleted = True
        target.is_active = False
        target.save()
        messages.success(request, f"User '{target.username}' was deleted (soft-delete).")
        return redirect("user_admin_list")

    linked_counts = {
        "posted_problems": target.posted_problems.count(),
        "assigned_problems": target.assigned_problems.count(),
        "led_teams": target.led_teams.count(),
        "team_memberships": target.team_memberships.count(),
    }
    return render(request, "users/admin_delete_confirm.html", {
        "target": target, "linked_counts": linked_counts,
    })
