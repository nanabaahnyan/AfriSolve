from celery import shared_task
from django.utils import timezone

from .models import TeamInvitation


@shared_task
def expire_stale_invitations():
    """Marks past-due pending invites 'expired', then marks any 'forming'
    team with zero accepted invites and no pending ones left as 'failed'
    (item 2) — run periodically via Celery beat, e.g. hourly."""
    from .views import _maybe_mark_team_failed

    stale = TeamInvitation.objects.filter(status='pending', expires_at__lt=timezone.now())
    teams_to_check = {inv.team_id: inv.team for inv in stale.select_related('team')}

    count = stale.update(status='expired', responded_at=timezone.now())

    for team in teams_to_check.values():
        _maybe_mark_team_failed(team)

    return count
