from django.utils import timezone
from rest_framework import generics, permissions, status, views
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied, ValidationError
from .models import Team, TeamMembership, TeamInvitation
from .serializers import TeamSerializer, TeamMembershipSerializer, TeamInvitationSerializer
from users.models import CustomUser
from notifications.utils import notify
from AfriSolve.signing_utils import make_token, read_token

TEAM_INVITE_SALT = "team-invite"
TEAM_INVITE_MAX_AGE = 7 * 24 * 60 * 60  # 7 days, matches TeamInvitation.expires_at default


def user_in_active_team(user):
    """Return True if the user already belongs to an active team."""
    return TeamMembership.objects.filter(
        developer=user,
        team__status='active'
    ).exists()


def _invite_urls(request, invitation):
    accept = request.build_absolute_uri(f"/teams/invites/{invitation.token}/accept/")
    decline = request.build_absolute_uri(f"/teams/invites/{invitation.token}/decline/")
    return accept, decline


def send_team_invite_email(invitation, accept_url, decline_url):
    """Branded HTML invite (with Accept/Decline buttons) instead of routing
    through the generic notify() helper, which only sends plain text — same
    reasoning as send_verification_email in users/views.py. Still creates the
    in-app Notification directly here so the dashboard's Pending Invitations
    list keeps working."""
    from email.utils import parseaddr

    from django.conf import settings
    from django.core.mail import EmailMultiAlternatives
    from django.template.loader import render_to_string
    from notifications.models import Notification

    member = invitation.invitee
    leader = invitation.invited_by
    team = invitation.team
    contact_email = parseaddr(settings.DEFAULT_FROM_EMAIL)[1]

    Notification.objects.create(
        user=member,
        message=f"{leader.username} invited you to join the team '{team.name}' — check your email or Pending Invitations to respond.",
    )

    if not (member.email and getattr(member, "email_notifications", True)):
        return

    plain_message = (
        f"{leader.username} invited you to join the team '{team.name}' on AfriSolve Hub.\n\n"
        f"Accept: {accept_url}\nDecline: {decline_url}\n\nThis invitation expires in 7 days.\n\n"
        f"---\nQuestions or concerns? Reach us at {contact_email}."
    )
    html_message = render_to_string("emails/team_invite.html", {
        "invitee_username": member.username,
        "leader_username": leader.username,
        "team_name": team.name,
        "accept_url": accept_url,
        "decline_url": decline_url,
        "contact_email": contact_email,
    })

    email = EmailMultiAlternatives(
        subject=f"AfriSolve Hub: team invite from {leader.username}",
        body=plain_message,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[member.email],
    )
    email.attach_alternative(html_message, "text/html")
    email.send(fail_silently=True)


def _create_team_with_invites(request, leader, name, description, member_usernames):
    """Shared by the DRF and SSR creation paths. Returns (team, error_message).

    Item 2: a team can no longer be created with zero members — at least one
    valid invitee username is required. The Team is created immediately in
    'forming' status with the leader attached; it only becomes 'active' once
    at least one invite is accepted (see accept_invite below).
    """
    if not leader.is_verified:
        return None, "You must verify your email address before creating a team."

    if not member_usernames:
        return None, "Select at least one developer to invite before creating a team."

    members = []
    for username in member_usernames:
        if username == leader.username:
            continue
        try:
            member = CustomUser.objects.get(username=username, role='developer')
        except CustomUser.DoesNotExist:
            return None, f"Developer '{username}' not found. Only developers can join teams."

        if user_in_active_team(member):
            return None, f"'{username}' is already in an active team and cannot join another."

        pending_invite = TeamInvitation.objects.filter(invitee=member, status='pending').first()
        if pending_invite:
            return None, f"'{username}' already has a pending invitation for team '{pending_invite.team.name}'."

        members.append(member)

    if not members:
        return None, "Select at least one developer to invite before creating a team."

    team = Team.objects.create(name=name, description=description, leader=leader, status='forming')
    TeamMembership.objects.create(team=team, developer=leader, role='Team Lead')

    for member in members:
        invitation = TeamInvitation.objects.create(team=team, invitee=member, invited_by=leader)
        invitation.token = make_token({'invite_id': invitation.id}, salt=TEAM_INVITE_SALT)
        invitation.save(update_fields=['token'])

        accept_url, decline_url = _invite_urls(request, invitation)
        send_team_invite_email(invitation, accept_url, decline_url)

    return team, None


def accept_invite(invitation, request_user=None):
    """Shared acceptance logic for the in-app respond endpoint and the
    email token link. Creates the membership and, on the team's first
    acceptance, flips it to 'active' — no admin approval step."""
    invitee = invitation.invitee
    if not invitee.is_verified:
        return False, "You must verify your email address before joining a team."
    if user_in_active_team(invitee):
        return False, "You are already in an active team."

    invitation.status = 'accepted'
    invitation.responded_at = timezone.now()
    invitation.save()

    team = invitation.team
    TeamMembership.objects.get_or_create(team=team, developer=invitee, defaults={'role': 'Member'})

    notify(user=team.leader, message=f"{invitee.username} accepted your invitation to join '{team.name}'.")

    if team.status == 'forming' and team.accepted_invite_count() >= 1:
        team.status = 'active'
        team.save()
        notify(user=team.leader, message=f"Team '{team.name}' is now active!")
        for m in team.memberships.exclude(developer=team.leader):
            notify(user=m.developer, message=f"Team '{team.name}' is now active! Welcome aboard.")

    return True, None


def decline_invite(invitation):
    invitation.status = 'declined'
    invitation.responded_at = timezone.now()
    invitation.save()
    notify(
        user=invitation.team.leader,
        message=f"{invitation.invitee.username} declined your invitation to join '{invitation.team.name}'.",
    )
    _maybe_mark_team_failed(invitation.team)


def _maybe_mark_team_failed(team):
    """If a forming team has no pending invites left and nobody has
    accepted, mark it failed rather than leaving it stuck forever."""
    if team.status != 'forming':
        return
    if team.accepted_invite_count() >= 1:
        return
    if team.has_pending_or_unresolved_invites():
        return
    team.status = 'failed'
    team.save()
    notify(
        user=team.leader,
        message=f"Team '{team.name}' could not form — no invited developers accepted before their invites were resolved. You can create a new team and invite others.",
    )


class TeamListCreateView(generics.ListCreateAPIView):
    serializer_class = TeamSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if user.is_staff or user.role == 'admin':
            return Team.objects.all().order_by('-created_at')
        return Team.objects.filter(memberships__developer=user).distinct().order_by('-created_at')

    def create(self, request, *args, **kwargs):
        user = request.user

        if user.role != 'developer' and not user.is_staff:
            return Response({"error": "Only developers can create teams."}, status=400)

        if user_in_active_team(user):
            return Response({"error": "You are already in an active team. A developer can only belong to one team."}, status=400)

        existing = Team.objects.filter(leader=user, status='forming').first()
        if existing:
            return Response({"error": f"You already have a team '{existing.name}' still forming. Wait for it to resolve before creating another."}, status=400)

        member_usernames = [u for u in request.data.get('member_usernames', []) if u]
        team, error = _create_team_with_invites(
            request, user, request.data.get('name'), request.data.get('description', ''), member_usernames
        )
        if error:
            return Response({"error": error}, status=400)

        return Response(TeamSerializer(team).data, status=201)


class TeamDetailView(generics.RetrieveUpdateAPIView):
    queryset = Team.objects.all()
    serializer_class = TeamSerializer
    permission_classes = [permissions.IsAuthenticated]

    def perform_update(self, serializer):
        team = self.get_object()
        if team.leader != self.request.user and not self.request.user.is_staff:
            raise PermissionDenied("Only the team leader can update team info.")
        serializer.save()


class TeamInvitationResponseView(views.APIView):
    """Developer accepts or declines a team invitation from inside the app."""
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, pk):
        try:
            invitation = TeamInvitation.objects.get(pk=pk, invitee=request.user)
        except TeamInvitation.DoesNotExist:
            return Response({"error": "Invitation not found."}, status=404)

        if invitation.status != 'pending':
            return Response({"error": "This invitation has already been responded to."}, status=400)
        if invitation.is_expired():
            invitation.status = 'expired'
            invitation.save()
            return Response({"error": "This invitation has expired."}, status=400)

        action = request.data.get('action')

        if action == 'accept':
            ok, error = accept_invite(invitation)
            if not ok:
                return Response({"error": error}, status=400)
        elif action == 'decline':
            decline_invite(invitation)
        else:
            return Response({"error": "Invalid action. Use 'accept' or 'decline'."}, status=400)

        return Response(TeamInvitationSerializer(invitation).data)


class MyInvitationsView(generics.ListAPIView):
    """List all pending invitations for the logged-in developer."""
    serializer_class = TeamInvitationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return TeamInvitation.objects.filter(invitee=self.request.user, status='pending').order_by('-invited_at')


# ──────────────────────────────────────────────
# Template (SSR) Views
# ──────────────────────────────────────────────
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from .forms import TeamForm


@login_required
def team_create_view(request):
    user = request.user
    if user.role != 'developer' and not user.is_staff:
        messages.error(request, "Only developers can create teams.")
        return redirect("dashboard")

    if user_in_active_team(user):
        messages.error(request, "You are already in an active team.")
        return redirect("dashboard")

    existing = Team.objects.filter(leader=user, status='forming').first()
    if existing:
        messages.error(request, f"You already have a team '{existing.name}' still forming. Wait for it to resolve before creating another.")
        return redirect("dashboard")

    if request.method == "POST":
        form = TeamForm(request.POST)
        if form.is_valid():
            raw_usernames = form.cleaned_data.get("member_usernames", "")
            member_usernames = [u.strip() for u in raw_usernames.split(",") if u.strip()]

            team, error = _create_team_with_invites(
                request, user, form.cleaned_data["name"], form.cleaned_data.get("description", ""), member_usernames
            )
            if error:
                messages.error(request, error)
            else:
                messages.success(request, f"Team '{team.name}' created and invitations sent. It becomes active once someone accepts.")
                return redirect("dashboard")
    else:
        form = TeamForm()

    return render(request, "teams/create.html", {"form": form})


@login_required
def team_detail_view(request, pk):
    team = get_object_or_404(Team, pk=pk)
    memberships = team.memberships.select_related('developer').all()
    user_is_member = memberships.filter(developer=request.user).exists()
    user_is_leader = (team.leader == request.user)

    if not (user_is_member or user_is_leader or request.user.is_staff or getattr(request.user, 'role', '') == 'admin'):
        return render(request, 'teams/detail.html', {'team': None, 'access_denied': True})

    return render(request, 'teams/detail.html', {
        'team': team,
        'memberships': memberships,
        'user_is_leader': user_is_leader,
        'access_denied': False,
    })


def _resolve_invite_token(token):
    payload = read_token(token, salt=TEAM_INVITE_SALT, max_age=TEAM_INVITE_MAX_AGE)
    if not payload:
        return None
    return TeamInvitation.objects.filter(pk=payload.get('invite_id'), token=token).first()


def team_invite_accept_view(request, token):
    invitation = _resolve_invite_token(token)
    if not invitation:
        messages.error(request, "This invite link is invalid or has expired.")
        return redirect("home")

    if invitation.status != 'pending':
        messages.info(request, "This invitation has already been responded to.")
    elif invitation.is_expired():
        invitation.status = 'expired'
        invitation.save()
        messages.error(request, "This invitation has expired.")
    else:
        ok, error = accept_invite(invitation)
        if ok:
            messages.success(request, f"You joined the team '{invitation.team.name}'! Log in to view it.")
        else:
            messages.error(request, error)

    return redirect("login" if not request.user.is_authenticated else "dashboard")


def team_invite_decline_view(request, token):
    invitation = _resolve_invite_token(token)
    if not invitation:
        messages.error(request, "This invite link is invalid or has expired.")
        return redirect("home")

    if invitation.status == 'pending':
        decline_invite(invitation)
        messages.info(request, f"You declined the invitation to join '{invitation.team.name}'.")
    else:
        messages.info(request, "This invitation has already been responded to.")

    return redirect("login" if not request.user.is_authenticated else "dashboard")
