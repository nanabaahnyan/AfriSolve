"""Shared chat authorization helpers, used by both the HTTP views and the
WebSocket consumer (FR-35) — kept separate from views.py to avoid the
consumer importing the whole DRF view module."""


def get_problem_team(problem):
    """Return the Team this specific problem was assigned to via a team
    application, or None if it was assigned to an individual — even if that
    individual also happens to lead/belong to some other active team. A
    membership-only check (does the assigned developer belong to *any*
    active team) would wrongly attribute a team member's own solo project
    to their team, since developers can take on solo work independently of
    whatever team they're part of."""
    if not problem.assigned_developer:
        return None
    from .models import Application
    application = Application.objects.filter(
        problem=problem, team__isnull=False, status='approved'
    ).select_related('team', 'team__leader').first()
    return application.team if application else None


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
