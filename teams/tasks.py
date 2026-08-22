from celery import shared_task
from django.utils import timezone

from .models import TeamInvitation


# Expires past-due pending invites, then fails any 'forming' team left with none pending/accepted. Run hourly via Celery beat.
@shared_task
def expire_stale_invitations():
    from .views import _maybe_mark_team_failed

    stale = TeamInvitation.objects.filter(status='pending', expires_at__lt=timezone.now())
    teams_to_check = {inv.team_id: inv.team for inv in stale.select_related('team')}

    count = stale.update(status='expired', responded_at=timezone.now())

    for team in teams_to_check.values():
        _maybe_mark_team_failed(team)

    return count
