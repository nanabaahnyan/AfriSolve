from rest_framework import generics, views, permissions, status
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAdminUser
from .models import CustomUser
from .serializers import CustomUserSerializer, ChangePasswordSerializer
from problems.models import Problem, Application
from teams.models import Team
from problems.serializers import ApplicationSerializer
from .verification import verify_ghana_card_logic

class IsAdminRoleUser(permissions.BasePermission):
    """Allows access to users who are either Django staff or have the 'admin' role."""
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and (request.user.role == 'admin' or request.user.is_staff))

class RegisterView(generics.CreateAPIView):
    queryset = CustomUser.objects.all()
    permission_classes = (AllowAny,)
    serializer_class = CustomUserSerializer

    def create(self, request, *args, **kwargs):
        # 1. Identity Verification
        card_front = request.FILES.get('ghana_card_front')
        card_back = request.FILES.get('ghana_card_back')
        card_number = request.data.get('ghana_card_number')
        selfie = request.FILES.get('profile_image')

        if not all([card_front, card_back, card_number, selfie]):
            return Response({"error": "Missing required verification data."}, status=status.HTTP_400_BAD_REQUEST)

        # Performance note: This takes a few seconds
        verification = verify_ghana_card_logic(card_front, card_number, selfie)

        if not (verification["id_match"] and verification["face_match"]):
            return Response({
                "error": verification["error"] or "Identity verification failed."
            }, status=status.HTTP_400_BAD_REQUEST)

        # 2. Proceed with registration if verified
        return super().create(request, *args, **kwargs)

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
from django.db.models import Avg
from .forms import LoginForm, RegisterForm, ProfileForm, SettingsForm
from problems.models import Problem, Application
from teams.models import Team, TeamInvitation, TeamMembership

def home_view(request):
    from django.db.models import Sum
    from problems.models import Problem, EscrowAgreement

    problems_posted = Problem.objects.count()
    problems_completed = Problem.objects.filter(status='completed').count()

    stats = {
        "problems_posted": problems_posted,
        "problems_completed": problems_completed,
        "developers": CustomUser.objects.filter(role='developer').count(),
        "escrow_volume": EscrowAgreement.objects.exclude(status='cancelled').aggregate(
            total=Sum('agreed_cost')
        )['total'] or 0,
    }

    # Real data for the hero's "workflow preview" cards — no placeholder content.
    latest_open_problem = Problem.objects.filter(status='open').order_by('-created_at').first()
    funded_escrow_volume = EscrowAgreement.objects.filter(
        status__in=['fully_funded', 'pending_release', 'completed']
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
        
    if request.method == "POST":
        form = LoginForm(request.POST)
        if form.is_valid():
            username = form.cleaned_data["username"]
            password = form.cleaned_data["password"]
            user = auth.authenticate(request, username=username, password=password)
            if user is not None:
                auth.login(request, user)
                messages.success(request, f"Welcome back, {user.username}!")
                return redirect("dashboard")
            else:
                messages.error(request, "Invalid username or password.")
    else:
        form = LoginForm()
        
    return render(request, "login.html", {"form": form})

def register_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
        
    default_role = request.GET.get("role", "poster")
    if default_role not in ["poster", "developer"]:
        default_role = "poster"

    IDENTITY_STEP_FIELDS = {'ghana_card_number', 'ghana_card_front', 'ghana_card_back', 'profile_image'}

    if request.method == "POST":
        form = RegisterForm(request.POST, request.FILES)
        if form.is_valid():
            # 1. Identity Verification
            card_front = request.FILES.get('ghana_card_front')
            card_back = request.FILES.get('ghana_card_back')
            card_number = form.cleaned_data.get('ghana_card_number')
            selfie = request.FILES.get('profile_image')

            # Performance note: This takes a few seconds
            verification = verify_ghana_card_logic(card_front, card_number, selfie)

            if not (verification["id_match"] and verification["face_match"]):
                err_msg = verification["error"] or "Identity verification failed."
                messages.error(request, err_msg)
                return render(request, "register.html", {"form": form, "default_role": default_role, "show_step_2": True})

            # 2. Save User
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
            user.verification_status = "pending"
            user.save()

            # FR-04: notify admins a new Ghana Card submission needs review.
            from notifications.utils import notify
            for admin in CustomUser.objects.filter(role="admin"):
                notify(
                    admin,
                    f"\U0001F4C7 New account '{user.username}' has registered and its Ghana Card is awaiting verification.",
                    subject="AfriSolve Hub: Ghana Card verification needed",
                )

            auth.login(request, user)
            messages.success(
                request,
                f"Registration successful! Welcome to AfriSolve, {user.username}! "
                "Your Ghana Card is pending admin verification — you'll be notified once it's approved.",
            )
            return redirect("dashboard")
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f"{field.capitalize()}: {error}")
            show_step_2 = bool(IDENTITY_STEP_FIELDS & set(form.errors.keys()))
            return render(request, "register.html", {"form": form, "default_role": default_role, "show_step_2": show_step_2})
    else:
        form = RegisterForm(initial={"role": default_role})

    return render(request, "register.html", {"form": form, "default_role": default_role})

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
        # Load admin metrics
        from django.db.models import Count, Sum
        from problems.models import EscrowAgreement

        pending_apps = Application.objects.filter(status='pending').order_by('-created_at')
        pending_teams = Team.objects.filter(status='pending_admin').order_by('-created_at')
        pending_verifications = CustomUser.objects.filter(verification_status='pending').order_by('date_joined')

        # FR-42: Escrow Management — all active (non-terminal) deposits.
        active_escrows = EscrowAgreement.objects.exclude(
            status__in=['completed', 'cancelled', 'forfeited_by_developer', 'forfeited_by_poster']
        ).select_related('problem').order_by('-created_at')

        # FR-45: analytics — problems by region, completion rate, active developers, total escrow volume.
        total_problems = Problem.objects.count()
        completed_problems_count = Problem.objects.filter(status='completed').count()
        completion_rate = round((completed_problems_count / total_problems) * 100) if total_problems else 0
        problems_by_region = (
            Problem.objects.exclude(location__isnull=True).exclude(location__exact='')
            .values('location').annotate(count=Count('id')).order_by('-count')[:10]
        )
        active_developers_count = CustomUser.objects.filter(
            role='developer', assigned_problems__status__in=['assigned', 'in_progress']
        ).distinct().count()
        total_escrow_volume = EscrowAgreement.objects.exclude(status='cancelled').aggregate(
            total=Sum('agreed_cost')
        )['total'] or 0

        context = {
            "total_users": CustomUser.objects.count(),
            "active_problems": Problem.objects.exclude(status='completed').count(),
            "completed_problems": completed_problems_count,
            "teams_created": Team.objects.count(),
            "pending_approvals": pending_apps,
            "pending_teams": pending_teams,
            "pending_verifications": pending_verifications,
            "active_escrows": active_escrows,
            "completion_rate": completion_rate,
            "problems_by_region": problems_by_region,
            "active_developers_count": active_developers_count,
            "total_escrow_volume": total_escrow_volume,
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
                "icon": "🚀",
            }
        elif performance_score >= 80:
            performance_note = {
                "title": "Strong track record",
                "text": f"{performance_score}% performance score across your projects. Keep up the delivery quality.",
                "icon": "🏆",
            }
        elif performance_score >= 60:
            performance_note = {
                "title": "Good progress",
                "text": f"{performance_score}% performance score. Completing active projects ahead of schedule will push this higher.",
                "icon": "📈",
            }
        else:
            performance_note = {
                "title": "Keep going",
                "text": "Completing your active projects is the fastest way to raise your score.",
                "icon": "💪",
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
            "is_developer": True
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
            "is_poster": True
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
    
    # Render page
    settings_form = SettingsForm(instance=user)
    return render(request, "settings.html", {"settings_form": settings_form})

@login_required
def user_detail_view(request, pk):
    target_user = get_object_or_404(CustomUser, pk=pk)
    is_admin_viewer = request.user.is_staff or request.user.role == 'admin'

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

        card_number = request.POST.get('ghana_card_number', '').strip()
        if card_number:
            target_user.ghana_card_number = card_number
        if request.FILES.get('ghana_card_front'):
            target_user.ghana_card_front = request.FILES['ghana_card_front']
        if request.FILES.get('ghana_card_back'):
            target_user.ghana_card_back = request.FILES['ghana_card_back']
        if new_password:
            target_user.set_password(new_password)

        target_user.save()
        messages.success(request, f"{target_user.username}'s account has been updated.")
        return redirect('user_profile_detail', pk=pk)

    # Calculate stats for profile page
    assigned_problems = Problem.objects.filter(assigned_developer=target_user)
    completed_count = assigned_problems.filter(status='completed').count()
    active_count = assigned_problems.exclude(status='completed').count()

    # NFR-05: Ghana Card number/images are admin-only, and every view is logged.
    if is_admin_viewer and target_user != request.user:
        from .models import GhanaCardAccessLog
        GhanaCardAccessLog.objects.create(accessed_user=target_user, accessed_by=request.user)

    context = {
        "profile_user": target_user,
        "completed_count": completed_count,
        "active_count": active_count,
        "can_view_ghana_card": is_admin_viewer,
        "can_view_card_number": request.user.is_superuser,
    }
    return render(request, "users/detail.html", context)


# ==========================================
# Ghana Card Admin Verification (FR-04 to FR-08, NFR-05)
# ==========================================
from django.http import FileResponse, Http404
from .models import GhanaCardAccessLog


def _is_admin_user(user):
    return user.is_authenticated and (user.is_staff or user.role == 'admin')


@login_required
def verification_queue_view(request):
    if not _is_admin_user(request.user):
        messages.error(request, "Admin access required.")
        return redirect("dashboard")

    pending_users = CustomUser.objects.filter(verification_status='pending').order_by('date_joined')
    return render(request, "users/verification_queue.html", {
        "pending_users": pending_users,
    })


@login_required
def verification_review_view(request, pk):
    """Full-detail review page for a single pending registration: Ghana Card
    number, front/back images, the signup selfie, and the applicant's basic
    info, so an admin can cross-check everything before approving/rejecting."""
    if not _is_admin_user(request.user):
        messages.error(request, "Admin access required.")
        return redirect("dashboard")

    target = get_object_or_404(CustomUser, pk=pk)

    # NFR-05: every admin view of a user's Ghana Card data is logged.
    GhanaCardAccessLog.objects.create(accessed_user=target, accessed_by=request.user)

    return render(request, "users/verification_review.html", {"target": target})


@login_required
def verification_decide_view(request, pk):
    if not _is_admin_user(request.user):
        messages.error(request, "Admin access required.")
        return redirect("dashboard")

    target = get_object_or_404(CustomUser, pk=pk)

    if request.method == "POST":
        from notifications.utils import notify
        action = request.POST.get("action")

        if action == "approve":
            target.verification_status = "verified"
            target.verified_at = timezone_now()
            target.verified_by = request.user
            target.save()
            notify(
                target,
                "✅ Your Ghana Card has been verified! You now have full access to post problems and apply for projects.",
                subject="AfriSolve Hub: Ghana Card verified",
            )
            messages.success(request, f"{target.username}'s Ghana Card has been verified.")
        elif action == "reject":
            reason = request.POST.get("reason", "").strip() or "Submitted Ghana Card could not be verified."
            target.verification_status = "rejected"
            target.verification_rejection_reason = reason
            target.verified_by = request.user
            target.save()
            notify(
                target,
                f"❌ Your Ghana Card submission was rejected: {reason}. Please update your profile with a valid card.",
                subject="AfriSolve Hub: Ghana Card verification rejected",
            )
            messages.success(request, f"{target.username}'s Ghana Card submission was rejected.")
        else:
            messages.error(request, "Invalid action.")

    return redirect("verification_queue")


@login_required
def ghana_card_image_view(request, pk, side):
    """Serves Ghana Card images only to admins, logging every access (NFR-05)."""
    if not _is_admin_user(request.user):
        raise Http404()

    target = get_object_or_404(CustomUser, pk=pk)
    image_field = target.ghana_card_front if side == "front" else target.ghana_card_back if side == "back" else None
    if not image_field:
        raise Http404()

    GhanaCardAccessLog.objects.create(accessed_user=target, accessed_by=request.user)

    return FileResponse(image_field.open('rb'), content_type='image/jpeg')


def timezone_now():
    from django.utils import timezone
    return timezone.now()