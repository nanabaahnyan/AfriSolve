"""Shared access-control helpers for template (SSR) views.

`_is_admin_user`-style inline checks were previously copy-pasted across
users/views.py and problems/views.py. This centralizes the pattern so new
admin-only views (item 1's CRUD, item 3's GitHub sync retry, etc.) don't
repeat it a fourth and fifth time. The SSR layer in this project is
function-based, so `admin_required`/`verified_required` (decorators) are the
primary API; `AdminRequiredMixin` is kept for any future class-based view.
"""

from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.shortcuts import redirect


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


def verified_required(view_func):
    """Blocks an action (posting/joining/applying) for is_verified=False users.

    Admins/staff are exempt so they're never locked out of their own tools.
    """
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


class AdminRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Class-based-view mixin: staff or role='admin' only."""

    def test_func(self):
        return is_admin_user(self.request.user)

    def handle_no_permission(self):
        if not self.request.user.is_authenticated:
            return super().handle_no_permission()
        messages.error(self.request, "Admin access required.")
        return redirect("dashboard")
