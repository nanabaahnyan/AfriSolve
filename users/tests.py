from unittest.mock import patch

from django.core import mail
from django.core.cache import cache
from django.test import TestCase, Client

from users.models import CustomUser
from AfriSolve.signing_utils import make_token
from users.views import EMAIL_VERIFY_SALT


class EmailVerificationTestCase(TestCase):
    def setUp(self):
        cache.clear()
        # RegisterForm.clean_email calls the live AbstractAPI reputation
        # check (item 8) — tests shouldn't depend on a real network call or
        # on example.com happening to look deliverable to a third party.
        deliverability_patcher = patch('users.forms.check_email_deliverability', return_value=(True, None))
        deliverability_patcher.start()
        self.addCleanup(deliverability_patcher.stop)

    def test_registration_sends_verification_email(self):
        c = Client()
        response = c.post('/register/', {
            'first_name': 'Ama', 'last_name': 'Owusu', 'email': 'ama@example.com',
            'password': 'Str0ng!Pass1', 'confirm_password': 'Str0ng!Pass1', 'role': 'developer',
        })
        self.assertEqual(response.status_code, 302)
        user = CustomUser.objects.get(email='ama@example.com')
        self.assertFalse(user.is_verified)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('verify-email', mail.outbox[0].body)

    def test_valid_token_verifies_user(self):
        user = CustomUser.objects.create_user(username='verify_me', password='pass123!', email='v@example.com', role='developer')
        token = make_token({'user_id': user.id}, salt=EMAIL_VERIFY_SALT)

        c = Client()
        c.login(username='verify_me', password='pass123!')
        response = c.get(f'/users/verify-email/{token}/')
        self.assertEqual(response.status_code, 302)
        user.refresh_from_db()
        self.assertTrue(user.is_verified)
        self.assertIsNotNone(user.verified_at)

    def test_tampered_token_rejected(self):
        user = CustomUser.objects.create_user(username='tampered', password='pass123!', email='t@example.com', role='developer')
        token = make_token({'user_id': user.id}, salt=EMAIL_VERIFY_SALT)
        bad_token = token[:-1] + ('a' if token[-1] != 'a' else 'b')

        c = Client()
        c.login(username='tampered', password='pass123!')
        response = c.get(f'/users/verify-email/{bad_token}/')
        self.assertEqual(response.status_code, 302)
        user.refresh_from_db()
        self.assertFalse(user.is_verified)

    def test_expired_token_rejected(self):
        from AfriSolve.signing_utils import read_token

        user = CustomUser.objects.create_user(username='expired_u', password='pass123!', email='e@example.com', role='developer')
        token = make_token({'user_id': user.id}, salt=EMAIL_VERIFY_SALT)

        # A negative max_age means the token is expired the instant it's checked.
        self.assertIsNone(read_token(token, salt=EMAIL_VERIFY_SALT, max_age=-1))

        c = Client()
        c.login(username='expired_u', password='pass123!')
        with patch('users.views.EMAIL_VERIFY_MAX_AGE', -1):
            response = c.get(f'/users/verify-email/{token}/')
        self.assertEqual(response.status_code, 302)
        user.refresh_from_db()
        self.assertFalse(user.is_verified)

    def test_unverified_user_blocked_from_posting(self):
        user = CustomUser.objects.create_user(username='unverified_poster', password='pass123!', role='poster')
        c = Client()
        c.login(username='unverified_poster', password='pass123!')
        response = c.post('/problems/post/', {
            'title': 'Test problem', 'category': 'Other', 'description': 'desc',
        })
        self.assertEqual(response.status_code, 200)  # re-renders the form with an error, no redirect
        from problems.models import Problem
        self.assertFalse(Problem.objects.filter(title='Test problem').exists())

    def test_unverified_user_blocked_from_creating_team(self):
        leader = CustomUser.objects.create_user(username='unverified_lead', password='pass123!', role='developer')
        CustomUser.objects.create_user(username='invitee_dev', password='pass123!', role='developer')
        c = Client()
        c.login(username='unverified_lead', password='pass123!')
        response = c.post('/teams/create/', {'name': 'Blocked Team', 'description': '', 'member_usernames': 'invitee_dev'})
        from teams.models import Team
        self.assertFalse(Team.objects.filter(name='Blocked Team').exists())

    def test_resend_rate_limited(self):
        user = CustomUser.objects.create_user(username='resend_me', password='pass123!', email='r@example.com', role='developer')
        c = Client()
        c.login(username='resend_me', password='pass123!')

        response = c.post('/users/resend-verification/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)

        response = c.post('/users/resend-verification/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)  # still 1 — second request was rate-limited
