# Acceptance testing: the golden-path business workflows a real poster/developer/admin would follow, verified against the SRS functional requirements. Run with `pipenv run python manage.py test problems.tests_acceptance`.
import decimal
from unittest.mock import patch

from django.test import TestCase, Client
from django.contrib.auth import get_user_model

from AfriSolve.signing_utils import make_token
from users.views import EMAIL_VERIFY_SALT
from problems.models import Problem, Application
from teams.models import Team, TeamInvitation, TeamMembership

User = get_user_model()


class RegistrationAndVerificationTestCase(TestCase):

    def setUp(self):
        # Registration calls out to AbstractAPI to check email deliverability — mock it so
        # tests don't depend on a real network call or reject @example.com as undeliverable.
        patcher = patch('users.forms.check_email_deliverability', return_value=(True, None))
        self.mock_email_check = patcher.start()
        self.addCleanup(patcher.stop)

    def test_registration_creates_unverified_user_with_auto_username(self):
        c = Client()
        resp = c.post('/register/', {
            'first_name': 'Test', 'last_name': 'User', 'email': 'accept_reg_test@example.com',
            'password': 'TestPass123!', 'confirm_password': 'TestPass123!', 'role': 'poster',
        }, follow=True)
        self.assertEqual(resp.status_code, 200)
        user = User.objects.get(email='accept_reg_test@example.com')
        self.assertFalse(user.is_verified)
        self.assertTrue(user.username)  # auto-generated since left blank

    # FR-01: role=admin injected directly into the POST body must be rejected, not just hidden from the UI dropdown.
    def test_role_admin_injection_is_rejected(self):
        c = Client()
        c.post('/register/', {
            'first_name': 'Bad', 'last_name': 'Actor', 'email': 'accept_reg_admin_test@example.com',
            'password': 'TestPass123!', 'confirm_password': 'TestPass123!', 'role': 'admin',
        })
        self.assertFalse(User.objects.filter(email='accept_reg_admin_test@example.com', role='admin').exists())

    def test_unverified_user_blocked_from_posting_until_verified(self):
        user = User.objects.create_user(username='accept_unverified', password='pass123!', role='poster', is_verified=False)
        c = Client()
        c.login(username='accept_unverified', password='pass123!')

        resp = c.post('/problems/post/', {
            'title': 'Should be blocked', 'category': 'Other', 'description': 'd',
        }, follow=True)
        self.assertFalse(Problem.objects.filter(title='Should be blocked').exists())

        token = make_token({'user_id': user.id}, salt=EMAIL_VERIFY_SALT)
        c.get(f'/users/verify-email/{token}/')
        user.refresh_from_db()
        self.assertTrue(user.is_verified)

        c.post('/problems/post/', {'title': 'Now allowed', 'category': 'Other', 'description': 'd'})
        self.assertTrue(Problem.objects.filter(title='Now allowed').exists())

    def test_tampered_verification_token_is_rejected(self):
        user = User.objects.create_user(username='accept_tamper', password='pass123!', role='poster', is_verified=False)
        c = Client()
        c.get('/users/verify-email/not-a-real-token/')
        user.refresh_from_db()
        self.assertFalse(user.is_verified)


class ApplicationApprovalTestCase(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(username='accept_admin', password='pass123!', role='admin', is_staff=True, is_verified=True)
        cls.poster = User.objects.create_user(username='accept_poster', password='pass123!', role='poster', is_verified=True)
        cls.developer = User.objects.create_user(username='accept_dev', password='pass123!', role='developer', is_verified=True)
        cls.problem = Problem.objects.create(
            title='Accept Flow Problem', category='Other', description='d', poster=cls.poster, status='open',
        )

    def test_apply_then_admin_approve_assigns_developer(self):
        dev_c = Client()
        dev_c.login(username='accept_dev', password='pass123!')
        resp = dev_c.post('/api/problems/applications/create/', {
            'problem': self.problem.pk, 'estimated_duration': '2 weeks', 'message': 'I can do this.',
        }, content_type='application/json')
        self.assertEqual(resp.status_code, 201, resp.content)
        application = Application.objects.get(problem=self.problem, developer=self.developer)

        # Only admin can approve — a poster trying directly must be denied.
        poster_c = Client()
        poster_c.login(username='accept_poster', password='pass123!')
        resp = poster_c.patch(f'/api/problems/applications/{application.pk}/respond/', {'action': 'approve'}, content_type='application/json')
        self.assertEqual(resp.status_code, 403)

        admin_c = Client()
        admin_c.login(username='accept_admin', password='pass123!')
        resp = admin_c.patch(f'/api/problems/applications/{application.pk}/respond/', {'action': 'approve'}, content_type='application/json')
        self.assertEqual(resp.status_code, 200, resp.content)

        self.problem.refresh_from_db()
        self.assertEqual(self.problem.assigned_developer, self.developer)
        self.assertEqual(self.problem.status, 'assigned')


class TeamFormationTestCase(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.leader = User.objects.create_user(username='accept_team_lead', password='pass123!', role='developer', is_verified=True)
        cls.invitee = User.objects.create_user(username='accept_team_mem', password='pass123!', role='developer', is_verified=True)

    def test_team_creation_requires_at_least_one_invitee(self):
        c = Client()
        c.login(username='accept_team_lead', password='pass123!')
        c.post('/teams/create/', {'name': 'No Members Team', 'description': 'd', 'member_usernames': ''})
        self.assertFalse(Team.objects.filter(name='No Members Team').exists())

    def test_team_starts_forming_and_activates_only_on_accept(self):
        c = Client()
        c.login(username='accept_team_lead', password='pass123!')
        c.post('/teams/create/', {
            'name': 'Forming Team', 'description': 'd', 'member_usernames': 'accept_team_mem',
        })
        team = Team.objects.get(name='Forming Team')
        self.assertEqual(team.status, 'forming')

        invitation = TeamInvitation.objects.get(team=team, invitee=self.invitee)
        Client().get(f'/teams/invites/{invitation.token}/accept/')

        team.refresh_from_db()
        self.assertEqual(team.status, 'active')
        self.assertTrue(TeamMembership.objects.filter(team=team, developer=self.invitee).exists())

    def test_declining_an_invite_does_not_activate_the_team(self):
        c = Client()
        c.login(username='accept_team_lead', password='pass123!')
        c.post('/teams/create/', {
            'name': 'Declined Team', 'description': 'd', 'member_usernames': 'accept_team_mem',
        })
        team = Team.objects.get(name='Declined Team')
        invitation = TeamInvitation.objects.get(team=team, invitee=self.invitee)
        Client().get(f'/teams/invites/{invitation.token}/decline/')

        team.refresh_from_db()
        self.assertNotEqual(team.status, 'active')


class AdminCrudTestCase(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(username='accept_crud_admin', password='pass123!', role='admin', is_staff=True, is_verified=True)
        cls.poster = User.objects.create_user(username='accept_crud_poster', password='pass123!', role='poster', is_verified=True)
        cls.developer = User.objects.create_user(username='accept_crud_dev', password='pass123!', role='developer', is_verified=True)

    def setUp(self):
        self.admin_c = Client()
        self.admin_c.login(username='accept_crud_admin', password='pass123!')

    def test_create_edit_soft_delete_user(self):
        self.admin_c.post('/users/admin/create/', {
            'username': 'crud_new_user', 'first_name': 'New', 'last_name': 'User',
            'email': 'crud_new_user@example.com', 'role': 'poster', 'password': 'TestPass123!',
        })
        user = User.objects.get(username='crud_new_user')
        self.assertFalse(user.is_deleted)

        self.admin_c.post(f'/users/admin/{user.pk}/delete/')
        user.refresh_from_db()
        self.assertTrue(user.is_deleted)  # soft-delete — row still exists

        # A fresh GET first drains the queued "created"/"deleted" flash messages, which would
        # otherwise still contain the username text and produce a false positive below.
        self.admin_c.get('/users/admin/')
        resp = self.admin_c.get('/users/admin/')
        self.assertNotContains(resp, '@crud_new_user')

    def test_assigned_problem_delete_blocked_without_confirmation_then_allowed_with_it(self):
        problem = Problem.objects.create(
            title='CRUD Delete Test', category='Other', description='d',
            poster=self.poster, assigned_developer=self.developer, status='assigned',
        )
        self.admin_c.post(f'/problems/admin/{problem.pk}/delete/', {})
        problem.refresh_from_db()
        self.assertFalse(problem.is_deleted)  # blocked — no confirmation checkbox

        self.admin_c.post(f'/problems/admin/{problem.pk}/delete/', {'confirm_disrupt': 'on'})
        problem.refresh_from_db()
        self.assertTrue(problem.is_deleted)


class ChatAccessTestCase(TestCase):

    def test_only_participants_can_read_or_write_chat(self):
        poster = User.objects.create_user(username='accept_chat_poster', password='pass123!', role='poster', is_verified=True)
        developer = User.objects.create_user(username='accept_chat_dev', password='pass123!', role='developer', is_verified=True)
        outsider = User.objects.create_user(username='accept_chat_outsider', password='pass123!', role='poster', is_verified=True)
        problem = Problem.objects.create(
            title='Chat Access Problem', category='Other', description='d',
            poster=poster, assigned_developer=developer, status='assigned',
        )

        poster_c = Client()
        poster_c.login(username='accept_chat_poster', password='pass123!')
        resp = poster_c.post(f'/api/problems/{problem.pk}/messages/', {'content': 'hello'}, content_type='application/json')
        self.assertEqual(resp.status_code, 201, resp.content)

        dev_c = Client()
        dev_c.login(username='accept_chat_dev', password='pass123!')
        resp = dev_c.get(f'/api/problems/{problem.pk}/messages/')
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(any(m['content'] == 'hello' for m in resp.json()))

        outsider_c = Client()
        outsider_c.login(username='accept_chat_outsider', password='pass123!')
        resp = outsider_c.get(f'/api/problems/{problem.pk}/messages/')
        self.assertIn(resp.status_code, (403, 404))
