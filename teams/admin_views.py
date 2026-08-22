# Admin dashboard CRUD for Teams. Teams have no soft-delete: deleting one here is real, cascading only to its TeamMembership/TeamInvitation rows, never to member CustomUser rows.

from django.contrib import messages
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.core.paginator import Paginator
from django.template.loader import render_to_string

from AfriSolve.mixins import admin_required
from .models import Team


@admin_required
def team_admin_list_view(request):
    teams = Team.objects.select_related('leader').order_by('-created_at')

    q = request.GET.get('q', '').strip()
    status = request.GET.get('status', '')

    if q:
        teams = teams.filter(Q(name__icontains=q) | Q(leader__username__icontains=q))
    if status in dict(Team.STATUS_CHOICES):
        teams = teams.filter(status=status)

    paginator = Paginator(teams, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    context = {
        "page_obj": page_obj,
        "status_choices": Team.STATUS_CHOICES,
        "q": q, "status": status,
    }

    if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('ajax') == '1':
        html = render_to_string("teams/_admin_list_results.html", context, request=request)
        return JsonResponse({"html": html})

    return render(request, "teams/admin_list.html", context)


@admin_required
def team_admin_delete_view(request, pk):
    team = get_object_or_404(Team, pk=pk)

    if request.method == "POST":
        from notifications.utils import notify

        other_members = [m.developer for m in team.memberships.exclude(developer=team.leader)]
        team_name = team.name
        team.delete()

        for member in other_members:
            notify(user=member, message=f"Team '{team_name}' was disbanded by an administrator. You have not been removed from AfriSolve Hub.")

        messages.success(request, f"Team '{team_name}' was deleted.")
        return redirect("teams:team_admin_list")

    member_count = team.memberships.exclude(developer=team.leader).count()
    return render(request, "teams/admin_delete_confirm.html", {
        "target": team, "member_count": member_count,
    })
