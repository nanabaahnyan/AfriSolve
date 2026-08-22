# Centralized admin/verification access-control helpers for SSR views, replacing copy-pasted inline checks.

from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.cache import cache
from django.shortcuts import redirect

# Brute-force guard for the SSR /login/ form (the DRF API login has its own DRF-throttle,
# see users/views.py::CustomTokenObtainPairView) — keyed per source IP via Django's cache.
LOGIN_THROTTLE_MAX_ATTEMPTS = 10
LOGIN_THROTTLE_WINDOW_SECONDS = 15 * 60


def _login_throttle_key(request):
    return f"login_throttle:{request.META.get('REMOTE_ADDR', 'unknown')}"


def is_login_rate_limited(request):
    return cache.get(_login_throttle_key(request), 0) >= LOGIN_THROTTLE_MAX_ATTEMPTS


def record_failed_login(request):
    key = _login_throttle_key(request)
    cache.set(key, cache.get(key, 0) + 1, LOGIN_THROTTLE_WINDOW_SECONDS)


def clear_failed_logins(request):
    cache.delete(_login_throttle_key(request))


def is_admin_user(user):
    return user.is_authenticated and (user.is_staff or user.role == 'admin')


def admin_required(view_func):
    @login_required
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not is_admin_user(request.user):
            messages.error(request, "Admin access required.")
            return redirect("dashboard")
        return view_func(request, *args, **kwargs)
    return wrapper


# Blocks posting/joining/applying for unverified users; admins/staff are exempt.
def verified_required(view_func):
    @login_required
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        user = request.user
        if not (user.is_verified or is_admin_user(user)):
            messages.error(
                request,
                "Please verify your email address before doing this. "
                "Check your inbox for the verification link, or resend it from your profile.",
            )
            return redirect("dashboard")
        return view_func(request, *args, **kwargs)
    return wrapper


# Class-based-view mixin equivalent of admin_required.
class AdminRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):

    def test_func(self):
        return is_admin_user(self.request.user)

    def handle_no_permission(self):
        if not self.request.user.is_authenticated:
            return super().handle_no_permission()
        messages.error(self.request, "Admin access required.")
        return redirect("dashboard")
