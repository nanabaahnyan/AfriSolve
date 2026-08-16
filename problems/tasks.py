from celery import shared_task
from django.utils import timezone


@shared_task
def sync_milestone_github_task(milestone_id):
    """Item 3: forks the project's GitHub repo into the admin account (or, if
    already forked, pulls the developer's latest commits into that fork) the
    moment a milestone is submitted — not when it's later confirmed, since
    the developer's own submission is what represents a progress update.
    Never raises — failures are recorded on the Milestone row for the admin
    dashboard's retry flow, and are logged, since the milestone-submit
    request itself must succeed regardless of whether the sync does."""
    from .models import Milestone
    from .github_sync import fork_repo_for_admin, GitHubSyncError

    try:
        milestone = Milestone.objects.select_related('problem').get(pk=milestone_id)
    except Milestone.DoesNotExist:
        return

    milestone.github_sync_status = 'pending'
    milestone.save(update_fields=['github_sync_status'])

    try:
        fork_url = fork_repo_for_admin(milestone.problem.github_repo_url)
    except GitHubSyncError as exc:
        milestone.github_sync_status = 'failed'
        milestone.github_sync_error = str(exc)
        milestone.save(update_fields=['github_sync_status', 'github_sync_error'])
        import logging
        logging.getLogger(__name__).warning(
            "GitHub sync failed for milestone %s: %s", milestone_id, exc
        )
        return

    milestone.github_sync_status = 'synced'
    milestone.github_fork_url = fork_url
    milestone.github_synced_at = timezone.now()
    milestone.github_sync_error = ''
    milestone.save(update_fields=['github_sync_status', 'github_fork_url', 'github_synced_at', 'github_sync_error'])
