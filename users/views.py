from rest_framework import generics, views, permissions, status
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAdminUser
from .models import CustomUser
from .serializers import CustomUserSerializer, ChangePasswordSerializer
from problems.models import Problem, Application
from teams.models import Team
from problems.serializers import ApplicationSerializer

class IsAdminRoleUser(permissions.BasePermission):
    """Allows access to users who are either Django staff or have the 'admin' role."""
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and (request.user.role == 'admin' or request.user.is_staff))


# ==========================================
# Email verification (item 6, replaces Ghana Card KYC)
# ==========================================
EMAIL_VERIFY_SALT = "email-verify"
EMAIL_VERIFY_MAX_AGE = 24 * 60 * 60  # 24 hours


def send_verification_email(user, request):
    """Sends the verification link as a branded HTML email (with a plain-text
    fallback for clients that don't render HTML) rather than the notify()
    helper — notify() skips email when the user has email_notifications=False,
    but verification is not an optional notification the user can opt out of
    and still expect to verify."""
    import logging
    from email.utils import parseaddr

    from django.conf import settings
    from django.core.mail import EmailMultiAlternatives
    from django.template.loader import render_to_string
    from AfriSolve.signing_utils import make_token
    from notifications.models import Notification

    logger = logging.getLogger(__name__)

    token = make_token({'user_id': user.id}, salt=EMAIL_VERIFY_SALT)
    verify_url = request.build_absolute_uri(f"/users/verify-email/{token}/")
    contact_email = parseaddr(settings.DEFAULT_FROM_EMAIL)[1]

    plain_message = (
        f"Welcome to AfriSolve Hub! Confirm your email address to unlock posting, "
        f"applying, and joining teams: {verify_url}\n\nThis link expires in 24 hours.\n\n"
        f"---\nQuestions or concerns? Reach us at {contact_email}."
    )
    html_message = render_to_string("emails/verify_email.html", {
        "username": user.username,
        "email": user.email,
        "verify_url": verify_url,
        "contact_email": contact_email,
    })

    Notification.objects.create(
        user=user,
        message="A verification link was sent to your email — check your inbox to confirm your address.",
    )
    email = EmailMultiAlternatives(
        subject="AfriSolve Hub: Confirm your email address",
        body=plain_message,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[user.email],
    )
    email.attach_alternative(html_message, "text/html")
    try:
        email.send(fail_silently=False)
    except Exception:
        # Registration must still succeed even if the mail server is down —
        # but the failure has to be visible somewhere, not swallowed like
        # fail_silently=True used to do (that's what made a dead SMTP
        # connection indistinguishable from a successfully sent email).
        logger.exception("Failed to send verification email to %s (user_id=%s)", user.email, user.id)

class RegisterView(generics.CreateAPIView):
    """Item 6: no identity verification blocks registration anymore — the
    account is created immediately (unverified) and a signed email
    verification link is sent. See send_verification_email below."""
    queryset = CustomUser.objects.all()
    permission_classes = (AllowAny,)
    serializer_class = CustomUserSerializer

    def perform_create(self, serializer):
        user = serializer.save()
        send_verification_email(user, self.request)

class UserListView(generics.ListAPIView):
    queryset = CustomUser.objects.all()
    serializer_class = CustomUserSerializer
    permission_classes = [permissions.IsAuthenticated, IsAdminRoleUser]

class UserDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = CustomUser.objects.all()
    serializer_class = CustomUserSerializer
    permission_classes = [permissions.IsAuthenticated, IsAdminRoleUser]

class DashboardStatsView(views.APIView):
    permission_classes = [permissions.IsAuthenticated, IsAdminRoleUser]

    def get(self, request):
        pending_apps = Application.objects.filter(status='pending').order_by('-created_at')
        stats = {
            'totalUsers': CustomUser.objects.count(),
            'activeProblems': Problem.objects.exclude(status='completed').count(),
            'completedProblems': Problem.objects.filter(status='completed').count(),
            'teamsCreated': Team.objects.count(),
            'pendingApprovalsCount': pending_apps.count(),
            'pendingApprovals': ApplicationSerializer(pending_apps, many=True).data,
        }
        return Response(stats)

from rest_framework_simplejwt.views import TokenObtainPairView
from .serializers import CustomTokenObtainPairSerializer

class CustomTokenObtainPairView(TokenObtainPairView):
    serializer_class = CustomTokenObtainPairSerializer

class ProfileUpdateView(generics.RetrieveUpdateAPIView):
    serializer_class = CustomUserSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_object(self):
        return self.request.user

class ChangePasswordView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            user = request.user
            user.set_password(serializer.validated_data.get("new_password"))
            user.save()
            return Response({"message": "Password updated successfully"}, status=status.HTTP_200_OK)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

class DeactivateAccountView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        user = request.user
        user.is_active = False
        user.save()
        return Response({"message": "Account deactivated"}, status=status.HTTP_200_OK)


# ==========================================
# Native Django Template / SSR Frontend Views
# ==========================================

import random
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import auth, messages
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.db.models import Avg
from .forms import LoginForm, RegisterForm, ProfileForm, SettingsForm
from problems.models import Problem, Application
from teams.models import Team, TeamInvitation, TeamMembership

def home_view(request):
    from django.db.models import Sum
    from problems.models import Problem, Escrow

    problems_posted = Problem.objects.count()
    problems_completed = Problem.objects.filter(status='completed').count()

    stats = {
        "problems_posted": problems_posted,
        "problems_completed": problems_completed,
        "developers": CustomUser.objects.filter(role='developer').count(),
        "escrow_volume": Escrow.objects.exclude(status='cancelled').aggregate(
            total=Sum('agreed_cost')
        )['total'] or 0,
    }

    # Real data for the hero's "workflow preview" cards — no placeholder content.
    latest_open_problem = Problem.objects.filter(status='open').order_by('-created_at').first()
    funded_escrow_volume = Escrow.objects.filter(
        status__in=['funded', 'awaiting_topup', 'completed']
    ).aggregate(total=Sum('agreed_cost'))['total'] or 0
    completion_rate = round((problems_completed / problems_posted) * 100) if problems_posted else 0

    return render(request, "home.html", {
        "stats": stats,
        "latest_open_problem": latest_open_problem,
        "funded_escrow_volume": funded_escrow_volume,
        "completion_rate": completion_rate,
    })

def faq_view(request):
    return render(request, "faq.html")

def terms_view(request):
    return render(request, "terms.html")

def privacy_view(request):
    return render(request, "privacy.html")

def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    from django.utils.http import url_has_allowed_host_and_scheme

    next_url = request.POST.get("next") or request.GET.get("next", "")

    if request.method == "POST":
        form = LoginForm(request.POST)
        if form.is_valid():
            username = form.cleaned_data["username"]
            password = form.cleaned_data["password"]
            user = auth.authenticate(request, username=username, password=password)
            if user is not None:
                auth.login(request, user)
                messages.success(request, f"Welcome back, {user.username}!")
                # Honor `next` (e.g. the login_required redirect from an
                # emailed verification link) so logging in doesn't strand
                # the user on the dashboard instead of finishing what they
                # clicked through for.
                if next_url and url_has_allowed_host_and_scheme(
                    next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
                ):
                    return redirect(next_url)
                return redirect("dashboard")
            else:
                messages.error(request, "Invalid username or password.")
    else:
        form = LoginForm()

    return render(request, "login.html", {"form": form, "next": next_url})

def register_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    default_role = request.GET.get("role", "poster")
    if default_role not in ["poster", "developer"]:
        default_role = "poster"

    if request.method == "POST":
        form = RegisterForm(request.POST, request.FILES)
        if form.is_valid():
            user = form.save(commit=False)

            # Generate username if not provided
            if not user.username:
                first = form.cleaned_data.get('first_name', '').lower()
                last = form.cleaned_data.get('last_name', '').lower()
                random_num = random.randint(1000, 9999)
                base_username = f"{first}_{last}" if first and last else "user"
                username = f"{base_username}_{random_num}"

                # Ensure uniqueness
                while CustomUser.objects.filter(username=username).exists():
                    random_num = random.randint(1000, 9999)
                    username = f"{base_username}_{random_num}"

                user.username = username

            # Set password securely
            user.set_password(form.cleaned_data["password"])
            user.is_staff = (user.role == "admin")
            user.save()

            send_verification_email(user, request)

            auth.login(request, user)
            messages.success(
                request,
                f"Registration successful! Welcome to AfriSolve, {user.username}! "
                "We've sent a verification link to your email — confirm it to unlock posting, "
                "applying, and joining teams.",
            )
            return redirect("dashboard")
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f"{field.capitalize()}: {error}")
            return render(request, "register.html", {"form": form, "default_role": default_role})
    else:
        form = RegisterForm(initial={"role": default_role})

    return render(request, "register.html", {"form": form, "default_role": default_role})


@login_required
def verify_email_view(request, token):
    from AfriSolve.signing_utils import read_token

    payload = read_token(token, salt=EMAIL_VERIFY_SALT, max_age=EMAIL_VERIFY_MAX_AGE)
    if not payload:
        messages.error(request, "This verification link is invalid or has expired. Request a new one below.")
        return redirect("dashboard")

    if payload.get('user_id') != request.user.id:
        messages.error(request, "This verification link belongs to a different account. Log in as that account to use it.")
        return redirect("dashboard")

    if not request.user.is_verified:
        from django.utils import timezone
        request.user.is_verified = True
        request.user.verified_at = timezone.now()
        request.user.save(update_fields=['is_verified', 'verified_at'])
        messages.success(request, "Your email is verified! You can now post problems, apply, and join teams.")
    else:
        messages.info(request, "Your email is already verified.")

    return redirect("dashboard")


@login_required
@require_POST
def resend_verification_view(request):
    from django.core.cache import cache

    user = request.user
    if user.is_verified:
        messages.info(request, "Your email is already verified.")
        return redirect("dashboard")

    cache_key = f"resend-verification:{user.id}"
    if cache.get(cache_key):
        messages.error(request, "You can only request one verification email every 5 minutes. Please wait and try again.")
        return redirect("dashboard")

    send_verification_email(user, request)
    cache.set(cache_key, True, timeout=5 * 60)
    messages.success(request, "Verification email sent — check your inbox.")
    return redirect("dashboard")


@login_required
@require_POST
def complete_dashboard_tour_view(request):
    """Called when a developer/poster finishes or skips the dashboard
    onboarding tour — marks it seen so it never shows again for this user."""
    from django.http import JsonResponse

    if not request.user.has_seen_dashboard_tour:
        request.user.has_seen_dashboard_tour = True
        request.user.save(update_fields=['has_seen_dashboard_tour'])
    return JsonResponse({"ok": True})


def logout_view(request):
    auth.logout(request)
    messages.info(request, "You have been logged out.")
    return redirect("home")

@login_required
def dashboard_view(request):
    user = request.user
    is_admin = user.role == "admin" or user.is_staff
    is_developer = user.role == "developer"

    if is_admin:
        # The numeric summary cards (total users/problems/teams/escrows,
        # completion rate, etc.) are populated live via the item 7 analytics
        # AJAX endpoint (problems.analytics_views). Proposals, escrows, and
        # region breakdowns each have their own dedicated admin page now, so
        # this view no longer needs to load that data for the dashboard.
        context = {
            "is_admin": True
        }
    elif is_developer:
        # Developer views
        assigned_problems = Problem.objects.filter(assigned_developer=user).order_by('-created_at')
        teams = Team.objects.filter(memberships__developer=user).distinct().order_by('-created_at')
        invitations = TeamInvitation.objects.filter(invitee=user, status='pending').order_by('-invited_at')
        
        # Calculate stats for developer
        total = assigned_problems.count()
        completed = assigned_problems.filter(status='completed').count()
        in_progress = assigned_problems.filter(status__in=['assigned', 'in_progress']).count()
        avg_progress = 0
        if total > 0:
            avg_progress = round(sum(p.current_progress or 0 for p in assigned_problems) / total)
            
        completion_rate = round((completed / total) * 100) if total > 0 else 0
        performance_score = round((completion_rate * 0.6) + (avg_progress * 0.4))
        stars = max(1, min(5, round(performance_score / 20)))
        
        # Performance summary shown on the developer dashboard, based on
        # completion rate + average progress across assigned projects.
        if total == 0:
            performance_note = {
                "title": "Get started",
                "text": "Browse open problems and apply to your first project.",
                "icon": "rocket",
            }
        elif performance_score >= 80:
            performance_note = {
                "title": "Strong track record",
                "text": f"{performance_score}% performance score across your projects. Keep up the delivery quality.",
                "icon": "trophy",
            }
        elif performance_score >= 60:
            performance_note = {
                "title": "Good progress",
                "text": f"{performance_score}% performance score. Completing active projects ahead of schedule will push this higher.",
                "icon": "trending-up",
            }
        else:
            performance_note = {
                "title": "Keep going",
                "text": "Completing your active projects is the fastest way to raise your score.",
                "icon": "dumbbell",
            }

        context = {
            "projects": assigned_problems,
            "teams": teams,
            "invitations": invitations,
            "total_projects": total,
            "completed_projects": completed,
            "in_progress_projects": in_progress,
            "avg_progress": avg_progress,
            "performance_score": performance_score,
            "stars": stars,
            "stars_range": range(1, 6),
            "performance_note": performance_note,
            "is_developer": True,
            "show_tour": not user.has_seen_dashboard_tour,
        }
    else:
        # Poster views
        problems = Problem.objects.filter(poster=user).order_by('-created_at')
        completed = problems.filter(status='completed')
        in_development = problems.filter(status__in=['assigned', 'in_progress'])
        open_problems = problems.filter(status='open')

        context = {
            "total_posted": problems.count(),
            "completed_projects": completed,
            "in_development": in_development,
            "open_problems": open_problems,
            "is_poster": True,
            "show_tour": not user.has_seen_dashboard_tour,
        }

    return render(request, "dashboard.html", context)

@login_required
def profile_view(request):
    user = request.user
    if request.method == "POST":
        form = ProfileForm(request.POST, request.FILES, instance=user)
        if form.is_valid():
            form.save()
            messages.success(request, "Profile updated successfully!")
            return redirect("profile")
    else:
        form = ProfileForm(instance=user)
    
    return render(request, "profile.html", {"form": form})

@login_required
def settings_view(request):
    user = request.user
    
    if request.method == "POST":
        action = request.POST.get("action")
        
        if action == "update_settings":
            form = SettingsForm(request.POST, instance=user)
            if form.is_valid():
                form.save()
                messages.success(request, "Settings updated successfully!")
                return redirect("settings")
                
        elif action == "change_password":
            old_pass = request.POST.get("old_password")
            new_pass = request.POST.get("new_password")
            confirm_pass = request.POST.get("confirm_password")
            
            if not user.check_password(old_pass):
                messages.error(request, "Incorrect old password.")
            elif new_pass != confirm_pass:
                messages.error(request, "New passwords do not match.")
            else:
                user.set_password(new_pass)
                user.save()
                auth.update_session_auth_hash(request, user) # keep user logged in
                messages.success(request, "Password updated successfully!")
                return redirect("settings")
                
        elif action == "deactivate":
            user.is_active = False
            user.save()
            auth.logout(request)
            messages.info(request, "Your account has been deactivated.")
            return redirect("home")

        elif action == "update_payout":
            method = request.POST.get("payout_method")
            provider_code = request.POST.get("payout_provider_code", "").strip()
            provider_name = request.POST.get("payout_provider_name", "").strip()
            account_number = request.POST.get("payout_account_number", "").strip()

            if method not in dict(CustomUser.PAYOUT_METHOD_CHOICES) or not provider_code or not account_number:
                messages.error(request, "Select a payout method, provider, and enter your account number.")
                return redirect("settings")

            from problems.paystack import resolve_account_number, create_transfer_recipient, PayoutSetupError
            recipient_type = 'mobile_money' if method == 'mobile_money' else 'ghipss'

            resolved_name = resolve_account_number(account_number, provider_code)
            account_name = resolved_name or user.get_full_name() or user.username

            try:
                recipient_code = create_transfer_recipient(account_name, account_number, provider_code, recipient_type)
            except PayoutSetupError as exc:
                messages.error(request, f"Could not save payout details: {exc}")
                return redirect("settings")

            from django.utils import timezone as _tz
            user.payout_method = method
            user.payout_provider_code = provider_code
            user.payout_provider_name = provider_name
            user.payout_account_number = account_number
            user.payout_account_name = account_name
            user.paystack_recipient_code = recipient_code
            user.payout_verified_at = _tz.now()
            user.save()

            confirmation = f" Verified account holder: {resolved_name}." if resolved_name else ""
            messages.success(
                request,
                f"Payout details saved — {provider_name}, {account_number}.{confirmation} "
                f"Any milestone payouts waiting on this will be released automatically.",
            )

            from problems.escrow_engine import attempt_pending_payout_releases
            attempt_pending_payout_releases(user)

            return redirect("settings")

    # Render page
    settings_form = SettingsForm(instance=user)

    payout_providers = []
    if user.role == 'developer':
        from problems.paystack import list_mobile_money_providers, list_ghana_banks
        payout_providers = {
            'mobile_money': list_mobile_money_providers(),
            'bank': list_ghana_banks(),
        }

    return render(request, "settings.html", {
        "settings_form": settings_form,
        "payout_providers": payout_providers,
    })

@login_required
def user_detail_view(request, pk):
    target_user = get_object_or_404(CustomUser, pk=pk)
    is_admin_viewer = request.user.is_staff or request.user.role == 'admin'
    is_owner = request.user.id == target_user.id

    # Settings: Public Profile Visibility — a user who's turned this off is
    # only visible to themselves and admins, not to other posters/developers.
    if not target_user.public_profile and not is_owner and not is_admin_viewer:
        messages.error(request, "This profile is private.")
        return redirect('dashboard')

    if request.method == 'POST':
        if not is_admin_viewer:
            messages.error(request, "Admin access required.")
            return redirect('user_profile_detail', pk=pk)

        new_username = request.POST.get('username', '').strip()
        new_email = request.POST.get('email', '').strip()
        new_role = request.POST.get('role', target_user.role)
        new_password = request.POST.get('password', '').strip()

        if new_role not in dict(CustomUser.ROLE_CHOICES):
            messages.error(request, "Invalid role selection.")
            return redirect('user_profile_detail', pk=pk)

        if new_username:
            target_user.username = new_username
        if new_email:
            target_user.email = new_email
        target_user.role = new_role
        target_user.is_staff = (new_role == 'admin')

        was_verified = target_user.is_verified
        target_user.is_verified = bool(request.POST.get('is_verified'))
        if target_user.is_verified and not was_verified:
            from django.utils import timezone
            target_user.verified_at = timezone.now()

        if new_password:
            target_user.set_password(new_password)

        target_user.save()
        messages.success(request, f"{target_user.username}'s account has been updated.")
        return redirect('user_profile_detail', pk=pk)

    # Calculate stats for profile page
    assigned_problems = Problem.objects.filter(assigned_developer=target_user)
    completed_count = assigned_problems.filter(status='completed').count()
    active_count = assigned_problems.exclude(status='completed').count()

    context = {
        "profile_user": target_user,
        "completed_count": completed_count,
        "active_count": active_count,
        # Settings: Show Email Publicly — the owner and admins always see
        # it; everyone else only sees it if the profile owner opted in.
        "can_view_email": target_user.show_email or is_owner or is_admin_viewer,
    }
    return render(request, "users/detail.html", context)