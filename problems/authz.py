"""Shared chat authorization helpers, used by both the HTTP views and the
WebSocket consumer (FR-35) — kept separate from views.py to avoid the
consumer importing the whole DRF view module."""


def get_problem_team(problem):
    """Return the active Team of the assigned developer, or None if solo/unassigned."""
    if not problem.assigned_developer:
        return None
    from teams.models import TeamMembership
    membership = TeamMembership.objects.filter(
        developer=problem.assigned_developer,
        team__status='active'
    ).select_related('team', 'team__leader').first()
    return membership.team if membership else None


def is_authorized_for_chat(problem, user):
    """Return True if user may read/write messages for this problem."""
    if not user or not user.is_authenticated:
        return False
    if user == problem.poster or user.is_staff:
        return True
    if user == problem.assigned_developer:
        return True
    team = get_problem_team(problem)
    if team:
        from teams.models import TeamMembership
        return TeamMembership.objects.filter(team=team, developer=user).exists()
    return False


def get_chat_participants(problem):
    """Everyone with a standing seat in this problem's chat: the poster, the
    assigned developer, and (for a team project) the rest of the team."""
    participants = {problem.poster}
    if problem.assigned_developer:
        participants.add(problem.assigned_developer)
    team = get_problem_team(problem)
    if team:
        from teams.models import TeamMembership
        for membership in TeamMembership.objects.filter(team=team).select_related('developer'):
            participants.add(membership.developer)
    return participants
