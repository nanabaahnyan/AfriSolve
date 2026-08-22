# System testing: every route in the app, checked for every role. Run with `pipenv run python manage.py test problems.tests_system`.
from django.test import TestCase, Client
from django.contrib.auth import get_user_model

from problems.models import Problem
from teams.models import Team, TeamMembership

User = get_user_model()


class RoutePermissionSweepTestCase(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(username='sys_admin', password='pass123!', role='admin', is_staff=True, is_verified=True)
        cls.poster = User.objects.create_user(username='sys_poster', password='pass123!', role='poster', is_verified=True)
        cls.other_poster = User.objects.create_user(username='sys_poster2', password='pass123!', role='poster', is_verified=True)
        cls.developer = User.objects.create_user(username='sys_dev', password='pass123!', role='developer', is_verified=True)

        cls.problem = Problem.objects.create(
            title='System Test Problem', category='Other', description='d',
            poster=cls.poster, assigned_developer=cls.developer, status='assigned',
        )
        cls.team = Team.objects.create(name='Sys Test Team', leader=cls.developer, status='forming')
        TeamMembership.objects.create(team=cls.team, developer=cls.developer, role='leader')
        Team.objects.filter(pk=cls.team.pk).update(status='active')
        cls.team.refresh_from_db()

    def setUp(self):
        self.anon = Client()
        self.admin_c = Client()
        self.admin_c.login(username='sys_admin', password='pass123!')
        self.poster_c = Client()
        self.poster_c.login(username='sys_poster', password='pass123!')
        self.dev_c = Client()
        self.dev_c.login(username='sys_dev', password='pass123!')

    # -- SSR pages every authenticated user may reach --------------------------------
    def test_public_and_shared_pages_load_for_everyone(self):
        shared_pages = ['/', '/login/', '/register/', '/faq/', '/terms/', '/privacy/', '/problems/']
        for path in shared_pages:
            with self.subTest(path=path):
                self.assertEqual(self.anon.get(path).status_code, 200)

    def test_authenticated_only_pages_require_login(self):
        pages = ['/dashboard/', '/profile/', '/settings/', '/notifications/', '/problems/post/']
        for path in pages:
            with self.subTest(path=path, who='anonymous'):
                resp = self.anon.get(path)
                self.assertIn(resp.status_code, (302, 401, 403))
            with self.subTest(path=path, who='poster'):
                resp = self.poster_c.get(path)
                self.assertEqual(resp.status_code, 200)

    # -- Admin-only SSR pages: denied to poster/developer, allowed to admin ----------
    def test_admin_routes_denied_to_non_admins_and_allowed_to_admin(self):
        admin_routes = [
            '/problems/admin/', '/problems/admin/create/', '/problems/admin/github-sync/',
            '/problems/admin/analytics/', '/problems/admin/escrows/', '/problems/admin/proposals/',
            '/users/admin/', '/users/admin/create/',
            '/teams/admin/',
        ]
        for path in admin_routes:
            with self.subTest(path=path, who='poster'):
                resp = self.poster_c.get(path)
                self.assertIn(resp.status_code, (302, 403), f"poster should be denied at {path}")
            with self.subTest(path=path, who='developer'):
                resp = self.dev_c.get(path)
                self.assertIn(resp.status_code, (302, 403), f"developer should be denied at {path}")
            with self.subTest(path=path, who='admin'):
                resp = self.admin_c.get(path)
                self.assertEqual(resp.status_code, 200, f"admin should be allowed at {path}")

    def test_pk_scoped_admin_routes(self):
        edit_url = f'/problems/admin/{self.problem.pk}/edit/'
        self.assertIn(self.poster_c.get(edit_url).status_code, (302, 403))
        self.assertEqual(self.admin_c.get(edit_url).status_code, 200)

    # -- API endpoints: anonymous/unauthorized denied cleanly, never a 500 -----------
    def test_api_requires_auth_where_expected(self):
        protected_api_routes = [
            '/api/users/stats/', '/api/users/all/', '/api/problems/mine/',
            '/api/problems/applications/', '/api/teams/invitations/mine/', '/api/notifications/',
        ]
        for path in protected_api_routes:
            with self.subTest(path=path):
                resp = self.anon.get(path)
                self.assertIn(resp.status_code, (401, 403), f"anonymous should be denied JSON at {path}")

    def test_public_problem_api_readable_anonymously(self):
        # By design (IsAuthenticatedOrReadOnly) — public browsing of problems is intentional.
        resp = self.anon.get('/api/problems/')
        self.assertEqual(resp.status_code, 200)
        resp = self.anon.get(f'/api/problems/{self.problem.pk}/')
        self.assertEqual(resp.status_code, 200)

    # -- Nonexistent IDs must 404 cleanly, never 500 ----------------------------------
    def test_nonexistent_ids_return_clean_404_not_500(self):
        nonexistent_routes = [
            '/problems/999999/', '/problems/999999/chat/', '/api/problems/999999/', '/teams/999999/',
        ]
        for path in nonexistent_routes:
            with self.subTest(path=path):
                resp = self.poster_c.get(path)
                self.assertIn(resp.status_code, (404,), f"expected 404 at {path}, got {resp.status_code}")

    # -- Cross-user access: a poster with no stake in a problem shouldn't reach its chat --
    def test_unrelated_poster_denied_chat_access(self):
        resp = Client()
        resp.login(username='sys_poster2', password='pass123!')
        response = resp.get(f'/problems/{self.problem.pk}/chat/')
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'problems/chat_denied.html')
        api_response = resp.get(f'/api/problems/{self.problem.pk}/messages/')
        self.assertIn(api_response.status_code, (403, 404))

    def test_django_admin_site_reachable_for_admin(self):
        resp = self.admin_c.get('/admin/')
        self.assertEqual(resp.status_code, 200)
        resp = self.poster_c.get('/admin/')
        self.assertNotEqual(resp.status_code, 200)
