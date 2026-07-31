from django.test import TestCase, Client
from django.utils import timezone
from datetime import timedelta

from users.models import CustomUser
from .models import Team, TeamMembership, TeamInvitation
from .views import accept_invite, decline_invite
from .tasks import expire_stale_invitations


def make_dev(username):
    # is_verified=True — these tests exercise team business logic, not the
    # item 6 email-verification gate (covered separately in users/tests.py).
    return CustomUser.objects.create_user(username=username, role='developer', password='pass123!', is_verified=True)


class TeamInviteFlowTestCase(TestCase):
    def setUp(self):
        self.leader = make_dev('lead_dev')
        self.invitee_a = make_dev('invitee_a')
        self.invitee_b = make_dev('invitee_b')
        self.team = Team.objects.create(name='Test Team', leader=self.leader, status='forming')
        TeamMembership.objects.create(team=self.team, developer=self.leader, role='Team Lead')
        self.invite_a = TeamInvitation.objects.create(team=self.team, invitee=self.invitee_a, invited_by=self.leader)
        self.invite_b = TeamInvitation.objects.create(team=self.team, invitee=self.invitee_b, invited_by=self.leader)

    def test_accept_activates_team(self):
        ok, error = accept_invite(self.invite_a)
        self.assertTrue(ok, error)
        self.team.refresh_from_db()
        self.assertEqual(self.team.status, 'active')
        self.assertTrue(TeamMembership.objects.filter(team=self.team, developer=self.invitee_a).exists())

    def test_decline_keeps_team_forming_while_others_pending(self):
        decline_invite(self.invite_a)
        self.team.refresh_from_db()
        self.assertEqual(self.team.status, 'forming')
        self.invite_a.refresh_from_db()
        self.assertEqual(self.invite_a.status, 'declined')

    def test_all_declined_marks_team_failed(self):
        decline_invite(self.invite_a)
        decline_invite(self.invite_b)
        self.team.refresh_from_db()
        self.assertEqual(self.team.status, 'failed')

    def test_all_expired_marks_team_failed(self):
        TeamInvitation.objects.filter(pk__in=[self.invite_a.pk, self.invite_b.pk]).update(
            expires_at=timezone.now() - timedelta(days=1)
        )
        expire_stale_invitations()
        self.team.refresh_from_db()
        self.assertEqual(self.team.status, 'failed')
        self.invite_a.refresh_from_db()
        self.assertEqual(self.invite_a.status, 'expired')

    def test_cannot_force_team_active_with_zero_accepted(self):
        lone_team = Team.objects.create(name='Lone Team', leader=self.leader, status='forming')
        lone_team.status = 'active'
        with self.assertRaises(ValueError):
            lone_team.save()

    def test_creation_requires_at_least_one_invitee(self):
        c = Client()
        c.login(username='lead_dev', password='pass123!')
        response = c.post('/api/teams/', {'name': 'No Members Team', 'member_usernames': []}, content_type='application/json')
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Team.objects.filter(name='No Members Team').exists())
