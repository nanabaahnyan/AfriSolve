# Security testing: CSRF, IDOR, XSS, file-upload validation, password policy, rate limiting, webhook signatures. Run with `pipenv run python manage.py test problems.tests_security`.
import hashlib
import hmac
import json
import decimal

from django.conf import settings
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, Client
from django.contrib.auth import get_user_model

from problems.models import Problem, Escrow

User = get_user_model()


class CsrfEnforcementTestCase(TestCase):

    def test_ssr_post_without_csrf_token_is_rejected(self):
        user = User.objects.create_user(username='sec_csrf_user', password='pass123!', role='poster', is_verified=True)
        c = Client(enforce_csrf_checks=True)
        c.login(username='sec_csrf_user', password='pass123!')
        resp = c.post('/problems/post/', {'title': 'CSRF test', 'category': 'Other', 'description': 'd'})
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(Problem.objects.filter(title='CSRF test').exists())


class IdorTestCase(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.poster = User.objects.create_user(username='sec_idor_poster', password='pass123!', role='poster', is_verified=True)
        cls.developer = User.objects.create_user(username='sec_idor_dev', password='pass123!', role='developer', is_verified=True)
        cls.outsider = User.objects.create_user(username='sec_idor_outsider', password='pass123!', role='poster', is_verified=True)
        cls.problem = Problem.objects.create(
            title='IDOR Test Problem', category='Other', description='d',
            poster=cls.poster, assigned_developer=cls.developer, status='assigned',
        )
        cls.escrow = Escrow.objects.create(
            problem=cls.problem, agreed_cost=decimal.Decimal('500.00'),
            funding_percent_choice=100, proposed_by=cls.poster, status='funded',
        )

    def test_outsider_cannot_dispute_someone_elses_escrow(self):
        c = Client()
        c.login(username='sec_idor_outsider', password='pass123!')
        resp = c.patch(f'/api/problems/escrow/{self.escrow.pk}/dispute/', content_type='application/json')
        self.assertEqual(resp.status_code, 403)
        self.escrow.refresh_from_db()
        self.assertNotEqual(self.escrow.status, 'disputed')

    def test_outsider_cannot_view_another_users_full_profile_update(self):
        c = Client()
        c.login(username='sec_idor_outsider', password='pass123!')
        resp = c.patch('/api/users/profile/update/', {'first_name': 'Hacked'}, content_type='application/json')
        # Endpoint scopes to request.user — confirm it updated the outsider, not the poster.
        self.poster.refresh_from_db()
        self.assertNotEqual(self.poster.first_name, 'Hacked')


class XssEscapingTestCase(TestCase):

    def test_script_tag_in_problem_title_is_escaped_on_render(self):
        poster = User.objects.create_user(username='sec_xss_poster', password='pass123!', role='poster', is_verified=True)
        payload = '<script>alert(1)</script>'
        problem = Problem.objects.create(title=payload, category='Other', description=payload, poster=poster)

        c = Client()
        resp = c.get(f'/problems/{problem.pk}/')
        body = resp.content.decode()
        self.assertNotIn('<script>alert(1)</script>', body)
        self.assertIn('&lt;script&gt;', body)


class FileUploadValidationTestCase(TestCase):

    def test_non_image_rejected_as_problem_cover_image(self):
        poster = User.objects.create_user(username='sec_upload_poster', password='pass123!', role='poster', is_verified=True)
        c = Client()
        c.login(username='sec_upload_poster', password='pass123!')
        fake_image = SimpleUploadedFile('evil.jpg', b'not actually an image', content_type='image/jpeg')
        resp = c.post('/problems/post/', {
            'title': 'Bad image test', 'category': 'Other', 'description': 'd', 'image': fake_image,
        }, follow=True)
        self.assertEqual(resp.status_code, 200)  # handled gracefully, no 500
        self.assertFalse(Problem.objects.filter(title='Bad image test').exists())

    def test_disallowed_extension_rejected_as_chat_attachment(self):
        poster = User.objects.create_user(username='sec_upload_poster2', password='pass123!', role='poster', is_verified=True)
        problem = Problem.objects.create(title='Attach Test', category='Other', description='d', poster=poster)
        c = Client()
        c.login(username='sec_upload_poster2', password='pass123!')
        bad_file = SimpleUploadedFile('malware.exe', b'MZ fake', content_type='application/octet-stream')
        resp = c.post(f'/api/problems/{problem.pk}/messages/', {'content': 'hi', 'attachment': bad_file})
        self.assertEqual(resp.status_code, 400)


class PasswordPolicyTestCase(TestCase):

    def test_weak_password_rejected_via_api_registration(self):
        from users.serializers import CustomUserSerializer
        serializer = CustomUserSerializer(data={
            'username': 'sec_weakpw', 'email': 'sec_weakpw@example.com', 'password': 'a', 'role': 'poster',
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn('password', serializer.errors)


class RateLimitingTestCase(TestCase):

    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def test_ssr_login_locks_out_after_repeated_failures(self):
        User.objects.create_user(username='sec_ratelimit_user', password='CorrectPass123!', role='poster')
        c = Client()
        for _ in range(10):
            c.post('/login/', {'username': 'sec_ratelimit_user', 'password': 'wrongpass'})
        resp = c.post('/login/', {'username': 'sec_ratelimit_user', 'password': 'CorrectPass123!'}, follow=True)
        # 11th attempt is blocked by the throttle even with the correct password.
        self.assertContains(resp, 'Too many failed login attempts')

    def test_api_login_returns_429_after_repeated_failures(self):
        User.objects.create_user(username='sec_ratelimit_api', password='CorrectPass123!', role='poster')
        c = Client()
        statuses = []
        for _ in range(11):
            resp = c.post('/api/users/login/', {'username': 'sec_ratelimit_api', 'password': 'wrongpass'}, content_type='application/json')
            statuses.append(resp.status_code)
        self.assertIn(429, statuses)


class WebhookSignatureTestCase(TestCase):

    def test_webhook_rejects_missing_or_wrong_signature(self):
        c = Client()
        body = json.dumps({'event': 'charge.success', 'data': {'reference': 'deposit_1_deposit', 'amount': 10000}})

        resp = c.post('/api/problems/paystack/webhook/', data=body, content_type='application/json')
        self.assertEqual(resp.status_code, 401)  # no signature header at all

        resp = c.post(
            '/api/problems/paystack/webhook/', data=body, content_type='application/json',
            HTTP_X_PAYSTACK_SIGNATURE='not-the-real-signature',
        )
        self.assertEqual(resp.status_code, 401)

    def test_webhook_accepts_correctly_signed_payload(self):
        body = json.dumps({'event': 'charge.success', 'data': {'reference': 'no_such_escrow_999_deposit', 'amount': 10000}}).encode()
        secret = settings.PAYSTACK_WEBHOOK_SECRET.encode()
        signature = hmac.new(secret, body, hashlib.sha512).hexdigest()

        c = Client()
        resp = c.post(
            '/api/problems/paystack/webhook/', data=body, content_type='application/json',
            HTTP_X_PAYSTACK_SIGNATURE=signature,
        )
        self.assertEqual(resp.status_code, 200)  # signature accepted; reference just doesn't match a real escrow
