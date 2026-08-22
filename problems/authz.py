# Shared chat authorization helpers (FR-35), kept separate from views.py so the WebSocket consumer avoids importing the whole DRF view module.

# Returns the Team assigned to this problem via a team application, or None — checked this way (not membership) since a team member can also take on solo work independently of their team.
def get_problem_team(problem):
    if not problem.assigned_developer:
        return None
    from .models import Application
    application = Application.objects.filter(
        problem=problem, team__isnull=False, status='approved'
    ).select_related('team', 'team__leader').first()
    return application.team if application else None


# True if user may read/write messages for this problem.
def is_authorized_for_chat(problem, user):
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


# Everyone with a standing seat in this problem's chat: poster, assigned developer, and (team project) the rest of the team.
def get_chat_participants(problem):
    participants = {problem.poster}
    if problem.assigned_developer:
        participants.add(problem.assigned_developer)
    team = get_problem_team(problem)
    if team:
        from teams.models import TeamMembership
        for membership in TeamMembership.objects.filter(team=team).select_related('developer'):
            participants.add(membership.developer)
    return participants
