"""Admin dashboard CRUD for Users (item 1).

Soft-delete only: deleting a user sets is_deleted=True (and is_active=False)
rather than removing the row, since problems/teams/escrows keep FKs to them.
"""

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.core.paginator import Paginator
from django.template.loader import render_to_string

from AfriSolve.mixins import admin_required
from .models import CustomUser
from .forms import UserAdminCreateForm, UserAdminUpdateForm


@admin_required
def user_admin_list_view(request):
    users = CustomUser.objects.filter(is_deleted=False).order_by('-date_joined')

    q = request.GET.get('q', '').strip()
    role = request.GET.get('role', '')
    verification = request.GET.get('verification', '')

    if q:
        from django.db.models import Q
        users = users.filter(
            Q(username__icontains=q) | Q(email__icontains=q) |
            Q(first_name__icontains=q) | Q(last_name__icontains=q)
        )
    if role in dict(CustomUser.ROLE_CHOICES):
        users = users.filter(role=role)
    if verification == 'verified':
        users = users.filter(is_verified=True)
    elif verification == 'unverified':
        users = users.filter(is_verified=False)

    paginator = Paginator(users, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    context = {
        "page_obj": page_obj,
        "role_choices": CustomUser.ROLE_CHOICES,
        "q": q, "role": role, "verification": verification,
    }

    if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('ajax') == '1':
        html = render_to_string("users/_admin_list_results.html", context, request=request)
        return JsonResponse({"html": html})

    return render(request, "users/admin_list.html", context)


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
        from teams.models import Team
        from notifications.utils import notify

        # A team can't function without its leader — deleting the leader's
        # account disbands any team(s) they lead. This only removes the Team
        # (and its TeamMembership/TeamInvitation rows via cascade); the other
        # members' CustomUser accounts are never touched.
        led_teams = list(target.led_teams.all())
        for team in led_teams:
            other_members = [m.developer for m in team.memberships.exclude(developer=target)]
            team_name = team.name
            team.delete()
            for member in other_members:
                notify(user=member, message=f"Team '{team_name}' was disbanded because its leader's account was removed. You have not been removed from AfriSolve Hub.")

        target.is_deleted = True
        target.is_active = False
        target.save()

        if led_teams:
            messages.success(
                request,
                f"User '{target.username}' was deleted (soft-delete). "
                f"{len(led_teams)} team{'s' if len(led_teams) != 1 else ''} they led "
                f"{'were' if len(led_teams) != 1 else 'was'} disbanded (members were not removed).",
            )
        else:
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
