# Standalone manual smoke check — run directly with `python smoke_check_routes.py`, never via
# `manage.py test`. Deliberately named outside Django's test-discovery pattern (test*.py): this
# script writes real rows against whatever database DJANGO_SETTINGS_MODULE points at (it was
# previously named test_routes_final.py and got swept into `manage.py test`'s discovery, which
# ran this against the real dev database before the test-DB swap even happened).
import os
import django
from django.test import Client

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'AfriSolve.settings')
django.setup()

c = Client()
from users.models import CustomUser

user, created = CustomUser.objects.get_or_create(
    username='test_dev_checker_2',
    email='dev_checker_2@example.com',
    role='developer',
)
# Always reset password/active state, not just on first creation — this
# script reuses the same real-DB fixture across runs, and a stale password
# or an is_active flip from unrelated testing would otherwise silently
# break login() below without any indication why.
user.set_password('pass123!')
user.is_active = True
user.is_deleted = False
user.save()

logged_in = c.login(username='test_dev_checker_2', password='pass123!')
assert logged_in, "Login failed for test_dev_checker_2 — check credentials/is_active."
response = c.get('/dashboard/')
assert response.status_code == 200, f"Dashboard failed: {response.status_code}"

response = c.get('/teams/create/')
assert response.status_code == 200, f"Team create failed: {response.status_code}"

print("ALL FINAL ROUTE VALIDATIONS COMPLETED SUCCESSFULLY!")
