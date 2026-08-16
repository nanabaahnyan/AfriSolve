from decimal import Decimal, InvalidOperation

from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied
from .models import Problem, Application, Message, Escrow, EscrowTransaction, ProblemAttachment
from .serializers import ProblemSerializer, ApplicationSerializer, MessageSerializer, EscrowSerializer
from .authz import get_problem_team, is_authorized_for_chat, get_chat_participants

class ProblemListCreateView(generics.ListCreateAPIView):
    queryset = Problem.objects.all().order_by('-created_at')
    serializer_class = ProblemSerializer
    permission_classes = [permissions.IsAuthenticatedOrReadOnly]

    def perform_create(self, serializer):
        try:
            if self.request.user.role != 'poster' and not self.request.user.is_staff:
                raise Exception("Only posters can create problems.")
            if not self.request.user.is_verified and not self.request.user.is_staff:
                raise Exception("Please verify your email address before posting a problem.")
            serializer.save(poster=self.request.user)
        except Exception as e:
            raise PermissionDenied(str(e))


class MyProblemsView(generics.ListAPIView):
    """Returns only the problems posted by the authenticated user."""
    serializer_class = ProblemSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Problem.objects.filter(poster=self.request.user).order_by('-created_at')

class ProblemDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Problem.objects.all()
    serializer_class = ProblemSerializer
    permission_classes = [permissions.IsAuthenticatedOrReadOnly]

    def perform_update(self, serializer):
        try:
            problem = self.get_object()
            if problem.poster != self.request.user and not self.request.user.is_staff:
                raise Exception("Unauthorized to update this problem.")
            serializer.save()
        except Exception as e:
            raise PermissionDenied(str(e))

class ApplicationCreateView(generics.CreateAPIView):
    queryset = Application.objects.all()
    serializer_class = ApplicationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def perform_create(self, serializer):
        try:
            if self.request.user.role != 'developer':
                raise Exception("Only developers can apply for problems.")
            if not self.request.user.is_verified:
                raise Exception("Please verify your email address before applying for problems.")

            team = serializer.validated_data.get('team')
            if team and (team.leader != self.request.user or team.status != 'active'):
                raise Exception("You can only apply on behalf of an active team you lead.")

            application = serializer.save(developer=self.request.user)

            # Was missing entirely: the poster previously had no way to know
            # a new application came in short of manually checking their
            # dashboard's proposals list.
            from notifications.utils import notify
            notify(
                application.problem.poster,
                f"New application from {self.request.user.username} for '{application.problem.title}'.",
                subject=f"AfriSolve Hub: New application on '{application.problem.title}'",
            )
        except Exception as e:
            raise PermissionDenied(str(e))

class ApplicationListView(generics.ListAPIView):
    serializer_class = ApplicationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if user.is_staff:
            return Application.objects.all()
        if user.role == 'poster':
            return Application.objects.filter(problem__poster=user)
        return Application.objects.filter(developer=user)

class MessageListCreateView(generics.ListCreateAPIView):
    serializer_class = MessageSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        problem_id = self.kwargs['problem_id']
        problem = Problem.objects.select_related('poster', 'assigned_developer').get(id=problem_id)
        user = self.request.user

        # Poster, assigned developer, all team members, and admins may read
        if is_authorized_for_chat(problem, user):
            return Message.objects.filter(problem_id=problem_id).order_by('created_at')

        raise PermissionDenied("You are not authorized to view messages for this project.")

    def perform_create(self, serializer):
        problem_id = self.kwargs['problem_id']
        problem = Problem.objects.select_related('poster', 'assigned_developer').get(id=problem_id)
        user = self.request.user

        if is_authorized_for_chat(problem, user):
            message = serializer.save(sender=user, problem=problem)

            # FR-39/40: notify everyone else in the chat about the new message.
            if message.content and not message.content.startswith('SYSTEM:'):
                from notifications.utils import notify
                preview = message.content if len(message.content) <= 80 else message.content[:77] + '...'
                for recipient in get_chat_participants(problem):
                    if recipient != user:
                        # In-app only — an email per chat message would be
                        # spammy for an active conversation.
                        notify(
                            recipient,
                            f"New message from {user.username} on '{problem.title}': {preview}",
                            subject=f"AfriSolve Hub: New message on '{problem.title}'",
                            send_email=False,
                        )
        else:
            raise PermissionDenied("You are not authorized to send messages for this project.")

class ApplicationResponseView(generics.UpdateAPIView):
    queryset = Application.objects.all()
    serializer_class = ApplicationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, *args, **kwargs):
        application = self.get_object()
        problem = application.problem
        user = request.user

        # FR-18: only administrators review/approve/reject applications.
        if not user.is_staff and user.role != 'admin':
            return Response({"error": "Only administrators can approve or reject applications."}, status=status.HTTP_403_FORBIDDEN)

        action = request.data.get('action') # 'approve' or 'reject'

        if action == 'approve':
            from django.utils import timezone
            from notifications.utils import notify

            # Safety net for the "finish one before starting another" rule —
            # the submission-time check in problem_detail_view already
            # blocks most cases, but a developer/team could have multiple
            # pending applications submitted before either was approved.
            if application.team:
                if Application.objects.filter(team=application.team, status='approved').exclude(problem=problem).exclude(problem__status='completed').exists():
                    return Response({"error": f"Team '{application.team.name}' already has an active project — it must be completed before taking on another."}, status=status.HTTP_400_BAD_REQUEST)
            else:
                if Application.objects.filter(developer=application.developer, team__isnull=True, status='approved').exclude(problem=problem).exclude(problem__status='completed').exists():
                    return Response({"error": f"{application.developer.username} already has an active solo project — it must be completed before taking on another."}, status=status.HTTP_400_BAD_REQUEST)

            application.status = 'approved'
            application.save()

            # Update problem
            problem.status = 'assigned'
            problem.assigned_developer = application.developer
            problem.started_at = timezone.now()
            problem.save()

            # Reject other applications for this problem
            Application.objects.filter(problem=problem).exclude(id=application.id).update(status='rejected')

            # Auto-create a 0%-weight kickoff milestone so the developer can
            # submit their GitHub repo link immediately, without waiting on
            # an admin to define the project's real (paid) milestones first.
            # 0% weight means confirming it never releases any escrow funds
            # — it exists purely to capture the repo link and unblock the
            # GitHub fork-sync as early as possible.
            from .models import Milestone
            if not problem.milestones.exists():
                Milestone.objects.create(
                    problem=problem,
                    title='Project Kickoff & Repository Setup',
                    percentage_weight=0,
                    order=0,
                )

            notify(
                application.developer,
                f"Your application for '{problem.title}' has been approved! The project is now assigned to you.",
                subject="AfriSolve Hub: Application approved",
            )
            notify(
                problem.poster,
                f"{application.developer.username} has been assigned to your project '{problem.title}'.",
                subject="AfriSolve Hub: Developer assigned",
            )
            if application.team:
                for membership in application.team.memberships.exclude(developer=application.developer):
                    notify(
                        membership.developer,
                        f"Your team '{application.team.name}' has been assigned to project '{problem.title}'!",
                        subject="AfriSolve Hub: Team assigned",
                    )

            return Response({"message": "Application approved and developer assigned."})

        elif action == 'reject':
            from notifications.utils import notify
            application.status = 'rejected'
            application.save()
            notify(
                application.developer,
                f"Your application for '{problem.title}' was not approved this time.",
                subject="AfriSolve Hub: Application update",
            )
            return Response({"message": "Application rejected."})

        return Response({"error": "Invalid action. Use 'approve' or 'reject'"}, status=status.HTTP_400_BAD_REQUEST)


class EscrowProposeView(generics.CreateAPIView):
    """Admin sets the agreed cost and whether the poster funds 70% or 100%
    upfront. The developer pays nothing (item 4)."""
    serializer_class = EscrowSerializer
    permission_classes = [permissions.IsAuthenticated]

    def perform_create(self, serializer):
        problem_id = self.kwargs['problem_id']
        try:
            problem = Problem.objects.get(id=problem_id)
        except Problem.DoesNotExist:
            raise PermissionDenied("Project not found.")

        user = self.request.user

        if not user.is_staff and user.role != 'admin':
            raise PermissionDenied("Only administrators can propose the escrow agreement.")

        existing = Escrow.objects.filter(problem=problem).exclude(status='cancelled').first()
        if existing:
            raise PermissionDenied("An active escrow agreement already exists for this project.")

        agreed_cost = serializer.validated_data['agreed_cost']
        funding_percent_choice = serializer.validated_data.get('funding_percent_choice') or 100
        if funding_percent_choice not in (70, 100):
            raise PermissionDenied("funding_percent_choice must be 70 or 100.")

        escrow = serializer.save(
            problem=problem,
            proposed_by=user,
            status='agreed',
            funding_percent_choice=funding_percent_choice,
        )

        # Keep the Problem's displayed budget in sync with the agreed escrow
        # cost — otherwise admin list views show "—" even after an amount
        # has genuinely been set for the project.
        problem.budget = agreed_cost
        problem.save(update_fields=['budget'])

        Message.objects.create(
            problem=problem,
            sender=user,
            content=(
                f"SYSTEM: Administrator {user.username} has established a Project Escrow Agreement — "
                f"{agreed_cost} GHS total cost. The poster funds {escrow.funding_percent_choice}% upfront "
                f"({escrow.full_deposit_amount()} GHS). The developer pays nothing upfront; funds release "
                f"automatically as milestones are confirmed."
            )
        )


class EscrowAcceptView(generics.UpdateAPIView):
    """Kept for API completeness (a non-admin-initiated 'proposed' state);
    in practice EscrowProposeView sets 'agreed' directly, same as before."""
    queryset = Escrow.objects.all()
    serializer_class = EscrowSerializer
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, *args, **kwargs):
        escrow = self.get_object()
        user = request.user
        problem = escrow.problem

        if user == escrow.proposed_by:
            return Response({"error": "You cannot accept your own proposed agreement."}, status=status.HTTP_400_BAD_REQUEST)
        if user != problem.poster and user != problem.assigned_developer and not user.is_staff:
            return Response({"error": "Unauthorized to accept this escrow."}, status=status.HTTP_403_FORBIDDEN)
        if escrow.status != 'proposed':
            return Response({"error": f"Escrow is in {escrow.status} state and cannot be accepted."}, status=status.HTTP_400_BAD_REQUEST)

        escrow.status = 'agreed'
        escrow.save()

        Message.objects.create(
            problem=problem, sender=user,
            content=f"SYSTEM: {user.username} accepted the Escrow Agreement! The poster can now fund escrow to unlock the work."
        )
        return Response(EscrowSerializer(escrow).data)


class EscrowAgreeView(generics.UpdateAPIView):
    """FR-25: each party ticks a digital-consent checkbox before the poster
    may pay. developer_agreed now records consent to terms only — the
    developer/team lead owes no deposit."""
    queryset = Escrow.objects.all()
    serializer_class = EscrowSerializer
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, *args, **kwargs):
        from django.utils import timezone

        escrow = self.get_object()
        user = request.user
        problem = escrow.problem

        team = get_problem_team(problem)
        authorized_dev_party = team.leader if team else problem.assigned_developer

        if user == problem.poster:
            escrow.poster_agreed = True
            escrow.poster_agreed_at = timezone.now()
        elif user == authorized_dev_party:
            escrow.developer_agreed = True
            escrow.developer_agreed_at = timezone.now()
        else:
            return Response({"error": "Unauthorized to agree to this escrow."}, status=status.HTTP_403_FORBIDDEN)

        escrow.save()
        return Response(EscrowSerializer(escrow).data)


class EscrowVerifyPaymentView(generics.UpdateAPIView):
    """Handles both the poster's initial deposit (70%/100% of agreed_cost)
    and, when the escrow is 'awaiting_topup', the remaining-balance top-up.
    Only the poster funds escrow under the new model (item 4) — the
    developer/team lead pays nothing."""
    queryset = Escrow.objects.all()
    serializer_class = EscrowSerializer
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, *args, **kwargs):
        escrow = self.get_object()
        user = request.user
        problem = escrow.problem
        reference = request.data.get('reference')

        if not reference:
            return Response({"error": "Paystack payment reference is required."}, status=status.HTTP_400_BAD_REQUEST)

        if user != problem.poster and not user.is_staff:
            return Response({"error": "Only the project poster funds escrow."}, status=status.HTTP_403_FORBIDDEN)

        if not escrow.poster_agreed:
            return Response({"error": "You must digitally agree to the Project Agreement (see the PDF download) before paying."}, status=status.HTTP_400_BAD_REQUEST)

        if escrow.status == 'awaiting_topup':
            expected = escrow.topup_amount()
            tx_type = 'topup'
        elif escrow.status == 'agreed':
            expected = escrow.full_deposit_amount()
            tx_type = 'deposit'
        else:
            return Response({"error": f"Escrow is in '{escrow.status}' state and cannot accept a payment right now."}, status=status.HTTP_400_BAD_REQUEST)

        if expected <= 0:
            return Response({"error": "Nothing is currently due."}, status=status.HTTP_400_BAD_REQUEST)

        from .paystack import verify_paystack_payment
        verification = verify_paystack_payment(reference, expected)
        if not verification.get('status'):
            return Response({"error": verification.get('message', 'Paystack payment verification failed.')}, status=status.HTTP_400_BAD_REQUEST)

        import decimal
        amount = decimal.Decimal(str(expected)).quantize(decimal.Decimal('0.01'), rounding=decimal.ROUND_HALF_UP)
        EscrowTransaction.objects.create(escrow=escrow, type=tx_type, amount=amount, paystack_reference=reference)
        escrow.status = 'funded'

        if tx_type == 'deposit':
            problem.status = 'assigned'
            problem.save()
            system_msg = (
                f"SYSTEM: Poster funded escrow with {amount} GHS ({escrow.funding_percent_choice}% of "
                f"{escrow.agreed_cost} GHS agreed cost). Work is officially unlocked."
            )
        else:
            system_msg = f"SYSTEM: Poster topped up escrow with {amount} GHS. Blocked milestone releases will now be retried."

        escrow.save()
        Message.objects.create(problem=problem, sender=user, content=system_msg)

        if tx_type == 'topup':
            from .escrow_engine import attempt_pending_topup_releases
            attempt_pending_topup_releases(escrow)
            escrow.refresh_from_db()

        from notifications.utils import notify
        if problem.assigned_developer:
            notify(
                problem.assigned_developer,
                f"Escrow payment update for project '{problem.title}': {system_msg}",
                subject="AfriSolve Hub: Escrow payment update",
            )

        return Response(EscrowSerializer(escrow).data)


class EscrowDisputeView(generics.UpdateAPIView):
    queryset = Escrow.objects.all()
    serializer_class = EscrowSerializer
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, *args, **kwargs):
        escrow = self.get_object()
        user = request.user
        problem = escrow.problem

        if user != problem.poster and user != problem.assigned_developer and not user.is_staff:
            return Response({"error": "Unauthorized to dispute this project."}, status=status.HTTP_403_FORBIDDEN)

        if escrow.status not in ['funded', 'awaiting_topup']:
            return Response({"error": "Cannot dispute an inactive or completed escrow."}, status=status.HTTP_400_BAD_REQUEST)

        escrow.status = 'disputed'
        escrow.save()

        Message.objects.create(
            problem=problem, sender=user,
            content=f"SYSTEM: A dispute has been filed by {user.username} regarding this project. Escrow funds are frozen. An AfriSolve administrator will investigate and contact both parties."
        )
        return Response(EscrowSerializer(escrow).data)


class EscrowQuitView(generics.UpdateAPIView):
    """FR-26/27: a party reports quitting/abandoning the project. This flags
    the escrow for admin review; the payout/refund is a separate,
    manually-triggered admin action (FR-43, see EscrowForfeitView)."""
    queryset = Escrow.objects.all()
    serializer_class = EscrowSerializer
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, *args, **kwargs):
        escrow = self.get_object()
        user = request.user
        problem = escrow.problem
        reason = request.data.get('reason', '').strip() or 'No reason given.'

        team = get_problem_team(problem)
        authorized_dev_party = team.leader if team else problem.assigned_developer

        if user == problem.poster:
            quitting_party = 'poster'
        elif user == authorized_dev_party:
            quitting_party = 'developer'
        else:
            return Response({"error": "Only the poster or the assigned developer/team lead can report quitting."}, status=status.HTTP_403_FORBIDDEN)

        if escrow.status not in ['agreed', 'funded', 'awaiting_topup']:
            return Response({"error": f"Cannot quit an escrow in '{escrow.status}' state."}, status=status.HTTP_400_BAD_REQUEST)

        escrow.forfeited_party = quitting_party
        escrow.forfeit_reason = reason
        escrow.status = 'disputed'
        escrow.save()

        Message.objects.create(
            problem=problem, sender=user,
            content=(
                f"SYSTEM: {user.username} has reported quitting/cancelling this project. An administrator "
                f"will review and process the remaining escrow balance ({escrow.remaining_available()} GHS)."
            )
        )

        from notifications.utils import notify
        from users.models import CustomUser
        for admin in CustomUser.objects.filter(role='admin'):
            notify(
                admin,
                f"{user.username} reported quitting on project '{problem.title}'. Remaining escrow balance needs review.",
                subject="AfriSolve Hub: Forfeiture review needed",
            )

        return Response(EscrowSerializer(escrow).data)


class EscrowForfeitView(generics.UpdateAPIView):
    """FR-43: admin manually triggers payout of the escrow's remaining
    un-released balance — to the developer if the poster quit (forfeit), or
    back to the poster if the developer quit (refund), via
    problems.escrow_engine.process_forfeiture."""
    queryset = Escrow.objects.all()
    serializer_class = EscrowSerializer
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, *args, **kwargs):
        escrow = self.get_object()
        user = request.user

        if not user.is_staff and user.role != 'admin':
            return Response({"error": "Only administrators can process forfeiture/refund transfers."}, status=status.HTTP_403_FORBIDDEN)

        if not escrow.forfeited_party:
            return Response({"error": "No forfeiture has been reported for this escrow."}, status=status.HTTP_400_BAD_REQUEST)
        if escrow.status.startswith('forfeited_by_'):
            return Response({"error": "Forfeiture has already been processed."}, status=status.HTTP_400_BAD_REQUEST)

        remaining = escrow.remaining_available()
        if remaining <= 0:
            return Response({"error": "No remaining escrow balance to process."}, status=status.HTTP_400_BAD_REQUEST)

        from .escrow_engine import process_forfeiture
        ok, message = process_forfeiture(escrow, remaining)
        if not ok:
            return Response({"error": message}, status=status.HTTP_400_BAD_REQUEST)

        return Response(EscrowSerializer(escrow).data)


class EscrowActiveView(generics.GenericAPIView):
    serializer_class = EscrowSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, problem_id):
        try:
            problem = Problem.objects.select_related('poster', 'assigned_developer').get(id=problem_id)
        except Problem.DoesNotExist:
            return Response({"error": "Project not found."}, status=status.HTTP_404_NOT_FOUND)

        user = request.user
        if not is_authorized_for_chat(problem, user):
            return Response({"error": "Unauthorized to view escrow details."}, status=status.HTTP_403_FORBIDDEN)

        escrow = Escrow.objects.filter(problem=problem).exclude(status='cancelled').first()
        if not escrow:
            return Response(None, status=status.HTTP_200_OK)

        return Response(EscrowSerializer(escrow).data)


class EscrowTeamInfoView(generics.GenericAPIView):
    """Returns team context for the assigned developer side of a project.
    Used by the frontend to decide who shows the payment button and who can chat."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, problem_id):
        try:
            problem = Problem.objects.select_related('poster', 'assigned_developer').get(id=problem_id)
        except Problem.DoesNotExist:
            return Response({"error": "Project not found."}, status=status.HTTP_404_NOT_FOUND)

        user = request.user
        # Allow anyone who can chat to fetch team info
        if not is_authorized_for_chat(problem, user) and user != problem.poster and not user.is_staff:
            return Response({"error": "Unauthorized."}, status=status.HTTP_403_FORBIDDEN)

        if not problem.assigned_developer:
            return Response({
                "is_team_project": False,
                "team_name": None,
                "team_lead_id": None,
                "team_lead_username": None,
                "current_user_is_team_lead": False,
                "current_user_is_team_member": False,
            })

        team = get_problem_team(problem)

        if not team:
            # Solo developer
            return Response({
                "is_team_project": False,
                "team_name": None,
                "team_lead_id": problem.assigned_developer.id,
                "team_lead_username": problem.assigned_developer.username,
                "current_user_is_team_lead": user == problem.assigned_developer,
                "current_user_is_team_member": user == problem.assigned_developer,
            })

        from teams.models import TeamMembership
        user_in_team = TeamMembership.objects.filter(team=team, developer=user).exists()
        user_is_lead = (team.leader == user)

        return Response({
            "is_team_project": True,
            "team_name": team.name,
            "team_lead_id": team.leader.id,
            "team_lead_username": team.leader.username,
            "current_user_is_team_lead": user_is_lead,
            "current_user_is_team_member": user_in_team,
        })


# ──────────────────────────────────────────────
# Paystack Webhook (NFR-06/FR-24) — authoritative, signature-verified
# payment confirmation, independent of the client-triggered verify call above.
# ──────────────────────────────────────────────
import hmac
import hashlib
import json
import re as _re
from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST as _require_POST_webhook

# Our client generates references shaped like escrow_<id>_<type>_<...>
# so the webhook (which has no other link back to our escrow rows, since we
# don't call Paystack's Initialize Transaction endpoint server-side) can
# identify which deposit/top-up a given charge.success event belongs to.
# Only the poster ever pays into escrow under the new model (item 4).
_PAYSTACK_REF_PATTERN = _re.compile(r'^escrow_(\d+)_(deposit|topup)_')


@csrf_exempt
@_require_POST_webhook
def paystack_webhook_view(request):
    signature = request.headers.get('x-paystack-signature', '')
    secret = settings.PAYSTACK_WEBHOOK_SECRET.encode()
    expected_sig = hmac.new(secret, request.body, hashlib.sha512).hexdigest()

    if not signature or not hmac.compare_digest(expected_sig, signature):
        return HttpResponse(status=401)

    try:
        payload = json.loads(request.body)
    except ValueError:
        return HttpResponse(status=400)

    if payload.get('event') != 'charge.success':
        return HttpResponse(status=200)

    data = payload.get('data', {})
    reference = data.get('reference', '')
    amount_ghs = data.get('amount', 0) / 100.0

    match = _PAYSTACK_REF_PATTERN.match(reference)
    if not match:
        return HttpResponse(status=200)

    escrow_id, tx_type = match.group(1), match.group(2)
    escrow = Escrow.objects.filter(id=escrow_id).first()
    if not escrow:
        return HttpResponse(status=200)

    # NFR-11: idempotent — ignore a reference that's already been recorded
    # (replay protection).
    if EscrowTransaction.objects.filter(paystack_reference=reference).exists():
        return HttpResponse(status=200)

    expected = escrow.topup_amount() if tx_type == 'topup' else escrow.full_deposit_amount()
    if abs(amount_ghs - float(expected)) > 0.5:
        return HttpResponse(status=200)
    if escrow.status not in ('agreed', 'awaiting_topup', 'funded'):
        return HttpResponse(status=200)

    import decimal
    amount = decimal.Decimal(str(expected)).quantize(decimal.Decimal('0.01'), rounding=decimal.ROUND_HALF_UP)
    EscrowTransaction.objects.create(escrow=escrow, type=tx_type, amount=amount, paystack_reference=reference)
    escrow.status = 'funded'

    if tx_type == 'deposit':
        escrow.problem.status = 'assigned'
        escrow.problem.save()
    escrow.save()

    if tx_type == 'topup':
        from .escrow_engine import attempt_pending_topup_releases
        attempt_pending_topup_releases(escrow)

    Message.objects.create(
        problem=escrow.problem,
        sender=escrow.proposed_by,
        content=f"SYSTEM: Payment confirmed via Paystack webhook — {tx_type} of {amount} GHS."
    )

    return HttpResponse(status=200)


# ──────────────────────────────────────────────
# Template (SSR) Views
# ──────────────────────────────────────────────
from django.db.models import Q
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.template.loader import render_to_string
from django.views.decorators.http import require_POST
from django.contrib import messages as django_messages


def problem_list_view(request):
    # FR-10: the public board only shows unassigned problems.
    # One search box covers title, description, and location — a separate
    # location text filter alongside it was redundant.
    search_query = request.GET.get('q', '').strip()
    category = request.GET.get('category', '')
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')

    problems = Problem.objects.filter(status='open').order_by('-created_at')

    if search_query:
        problems = problems.filter(
            Q(title__icontains=search_query) | Q(description__icontains=search_query) | Q(location__icontains=search_query)
        )
    if category and category != 'All Categories':
        problems = problems.filter(category=category)
    if date_from:
        problems = problems.filter(created_at__date__gte=date_from)
    if date_to:
        problems = problems.filter(created_at__date__lte=date_to)

    context = {
        'problems': problems,
        'search_query': search_query,
        'selected_category': category,
        'date_from': date_from,
        'date_to': date_to,
        'categories': ['Health & Environment', 'Commerce', 'Education & Transport', 'Agriculture', 'Other'],
    }

    if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('ajax') == '1':
        html = render_to_string('problems/_list_results.html', context, request=request)
        return JsonResponse({'html': html})

    return render(request, 'problems/list.html', context)


@login_required
def escrow_agreement_pdf_view(request, escrow_id):
    """FR-25: downloadable PDF Project Agreement."""
    from django.http import HttpResponse
    escrow = get_object_or_404(Escrow, id=escrow_id)
    problem = escrow.problem

    if not is_authorized_for_chat(problem, request.user):
        return HttpResponse("Unauthorized", status=403)

    from .agreement import render_agreement_pdf
    pdf_bytes = render_agreement_pdf(escrow)

    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="agreement_{problem.id}.pdf"'
    return response


def problem_detail_view(request, pk):
    problem = get_object_or_404(Problem, pk=pk)
    user = request.user

    is_authorized_chat = False
    if user.is_authenticated:
        is_authorized_chat = is_authorized_for_chat(problem, user)

    # FR-13: locked problems are only fully visible to the assigned parties/admin.
    if problem.status != 'open' and not is_authorized_chat:
        return render(request, 'problems/locked.html', {'problem': problem})

    # Handle apply form POST (FR-14 individual, FR-17 team-on-behalf-of)
    if request.method == 'POST' and user.is_authenticated:
        if user.role != 'developer':
            django_messages.error(request, 'Only developers can apply for problems.')
        elif not user.is_verified:
            django_messages.error(request, 'Please verify your email address before applying for problems.')
        else:
            estimated_duration = request.POST.get('estimated_duration', '')
            message = request.POST.get('message', '')
            team_id = request.POST.get('team_id')

            team = None
            blocked = False
            if team_id:
                from teams.models import Team
                team = Team.objects.filter(id=team_id, leader=user, status='active').first()
                if not team:
                    django_messages.error(request, 'You can only apply on behalf of an active team you lead.')
                    return redirect('problems:detail', pk=pk)
                # A team must finish its current assignment before taking on
                # another — but this is independent of any solo work its
                # individual members are doing on the side.
                if Application.objects.filter(team=team, status='approved').exclude(problem__status='completed').exists():
                    django_messages.error(request, f"Team '{team.name}' already has an active project — it must be completed before taking on another.")
                    blocked = True
            else:
                # A solo developer must finish their own active solo
                # assignment first. Being on an active team project doesn't
                # block this — team and solo work are tracked independently.
                if Application.objects.filter(developer=user, team__isnull=True, status='approved').exclude(problem__status='completed').exists():
                    django_messages.error(request, 'You already have an active solo project — finish it before applying to another.')
                    blocked = True

            if blocked:
                return redirect('problems:detail', pk=pk)

            if estimated_duration:
                Application.objects.create(
                    problem=problem,
                    developer=user,
                    team=team,
                    estimated_duration=estimated_duration,
                    message=message,
                )
                from notifications.utils import notify
                notify(
                    problem.poster,
                    f"New application from {user.username} for '{problem.title}'.",
                    subject=f"AfriSolve Hub: New application on '{problem.title}'",
                )
                django_messages.success(request, 'Application submitted successfully!')
                return redirect('problems:detail', pk=pk)

    user_has_applied = False
    led_teams = []
    if user.is_authenticated:
        user_has_applied = Application.objects.filter(problem=problem, developer=user).exists()
        if user.role == 'developer':
            from teams.models import Team
            led_teams = Team.objects.filter(leader=user, status='active')

    return render(request, 'problems/detail.html', {
        'problem': problem,
        'is_authorized_chat': is_authorized_chat,
        'user_has_applied': user_has_applied,
        'led_teams': led_teams,
    })


@login_required
def problem_chat_view(request, pk):
    problem = get_object_or_404(Problem, pk=pk)
    user = request.user

    if not is_authorized_for_chat(problem, user):
        return render(request, 'problems/chat_denied.html', {'problem': problem})

    is_poster = (user == problem.poster)

    # Get team info
    team = get_problem_team(problem)
    team_info = None
    if team:
        from teams.models import TeamMembership
        team_info = {
            'is_team_project': True,
            'team_name': team.name,
            'team_lead_id': team.leader.id,
            'team_lead_username': team.leader.username,
            'current_user_is_team_lead': team.leader == user,
            'current_user_is_team_member': TeamMembership.objects.filter(team=team, developer=user).exists(),
        }
    elif problem.assigned_developer:
        team_info = {
            'is_team_project': False,
            'team_lead_id': problem.assigned_developer.id,
            'team_lead_username': problem.assigned_developer.username,
            'current_user_is_team_lead': user == problem.assigned_developer,
            'current_user_is_team_member': user == problem.assigned_developer,
        }

    # Get messages
    chat_messages = Message.objects.filter(problem=problem).order_by('created_at').select_related('sender')

    # Get active escrow
    escrow = Escrow.objects.filter(problem=problem).exclude(status='cancelled').first()

    # Item 4: the developer never pays into escrow anymore, but this still
    # identifies who's authorized to act on the dev side (agree/quit) — the
    # team lead for a team project, or the solo assigned developer.
    is_dev_side_authorized = False
    if team_info:
        is_dev_side_authorized = team_info.get('current_user_is_team_lead', False)
    elif problem.assigned_developer:
        is_dev_side_authorized = (user == problem.assigned_developer)

    return render(request, 'problems/chat.html', {
        'problem': problem,
        'chat_messages': chat_messages,
        'escrow': escrow,
        'is_poster': is_poster,
        'team_info': team_info,
        'is_dev_side_authorized': is_dev_side_authorized,
        'is_admin': user.is_staff or getattr(user, 'role', '') == 'admin',
        'paystack_public_key': settings.PAYSTACK_PUBLIC_KEY,
    })


@login_required
def problem_post_view(request):
    if request.method == 'POST':
        title = request.POST.get('title', '').strip()
        category = request.POST.get('category', '').strip()
        category_other = request.POST.get('category_other', '').strip()
        location = request.POST.get('location', '').strip()
        description = request.POST.get('description', '').strip()
        business_impact = request.POST.get('business_impact', '').strip()
        budget_raw = request.POST.get('budget', '').strip()

        if category == 'Other' and category_other:
            category = category_other

        budget = None
        if budget_raw:
            try:
                budget = Decimal(budget_raw)
                if budget < 0:
                    raise InvalidOperation
            except InvalidOperation:
                django_messages.error(request, 'Budget must be a valid positive number.')
                return render(request, 'problems/post.html', {
                    'categories': ['Health & Environment', 'Commerce', 'Education & Transport', 'Agriculture', 'Other'],
                })

        if not (title and category and description):
            django_messages.error(request, 'Title, category, and description are required.')
        elif request.user.role != 'poster' and not request.user.is_staff:
            django_messages.error(request, 'Only Posters can submit problems.')
        elif not request.user.is_verified and not request.user.is_staff:
            django_messages.error(request, 'Please verify your email address before posting a problem.')
        else:
            problem = Problem.objects.create(
                title=title,
                category=category,
                location=location,
                description=description,
                business_impact=business_impact,
                budget=budget,
                image=request.FILES.get('image'),
                poster=request.user,
            )
            for f in request.FILES.getlist('attachments'):
                ProblemAttachment.objects.create(problem=problem, file=f)
            django_messages.success(request, 'Problem posted successfully!')
            return redirect('dashboard')

    return render(request, 'problems/post.html', {
        'categories': ['Health & Environment', 'Commerce', 'Education & Transport', 'Agriculture', 'Other'],
    })


# ──────────────────────────────────────────────
# Milestones (item 3: GitHub sync, item 4: escrow release)
# ──────────────────────────────────────────────
from .models import Milestone
from django.core.exceptions import ValidationError as _DjangoValidationError


@login_required
def milestones_view(request, pk):
    problem = get_object_or_404(Problem, pk=pk)
    if not is_authorized_for_chat(problem, request.user):
        return render(request, 'problems/chat_denied.html', {'problem': problem})

    is_developer_side = (request.user == problem.assigned_developer) or (
        get_problem_team(problem) and get_problem_team(problem).leader == request.user
    )
    is_confirmer = (request.user == problem.poster) or request.user.is_staff or request.user.role == 'admin'

    from django.db.models import Sum
    import decimal
    total_weight = problem.milestones.exclude(status='rejected').aggregate(
        total=Sum('percentage_weight')
    )['total'] or decimal.Decimal('0')
    remaining_weight = decimal.Decimal('100') - total_weight

    return render(request, 'problems/milestones.html', {
        'problem': problem,
        'milestones': problem.milestones.all(),
        'is_developer_side': is_developer_side,
        'is_confirmer': is_confirmer,
        'total_weight': total_weight,
        'remaining_weight': remaining_weight,
    })


def _enqueue_github_sync(milestone):
    """Kicks off the fork-or-pull-latest task for this milestone's repo.
    Never raises — the caller's request must always succeed regardless of
    whether the sync could even be *enqueued* (no Celery worker/broker
    running locally), not just whether the GitHub API call later fails."""
    try:
        from .tasks import sync_milestone_github_task
        sync_milestone_github_task.delay(milestone.id)
        return "GitHub sync started."
    except Exception as exc:
        milestone.github_sync_status = 'failed'
        milestone.github_sync_error = f"Could not queue sync task: {exc}"
        milestone.save(update_fields=['github_sync_status', 'github_sync_error'])
        import logging
        logging.getLogger(__name__).warning("Could not enqueue GitHub sync for milestone %s: %s", milestone.id, exc)
        return "GitHub sync could not be started (see admin GitHub Sync Status to retry)."


def _attempt_escrow_release(problem, milestone):
    """Attempts the proportional escrow release for a confirmed milestone.
    A no-op (returns '') if the project has no escrow yet — e.g. the
    0%-weight kickoff milestone, which is often auto-confirmed before an
    admin has even proposed a cost."""
    escrow = getattr(problem, 'escrow', None)
    if not escrow:
        return ""
    from .escrow_engine import release_milestone
    _released, release_msg = release_milestone(milestone)
    return f" {release_msg}"


@login_required
@require_POST
def milestone_submit_view(request, pk):
    """Developer marks a milestone 'submitted'. A valid GitHub repo URL is
    required — either already set on the Problem, or provided in this
    submission, per item 3. Submitting is what triggers the GitHub
    fork-or-pull-latest sync (not confirming) — the developer's own act of
    updating their progress is what pulls their latest commits into the
    admin's copy, with no separate admin action needed for that part.

    A 0%-weight milestone (e.g. the auto-created kickoff/repo-setup
    checkpoint) carries no payment, so it's auto-confirmed immediately on
    submission instead of waiting on the poster/admin — there's nothing
    financial to gate. Real, weighted milestones still require the poster
    or an admin to confirm them before any escrow funds release."""
    problem = get_object_or_404(Problem, pk=pk)
    milestone = get_object_or_404(Milestone, pk=request.POST.get('milestone_id'), problem=problem)

    team = get_problem_team(problem)
    is_authorized_dev = (request.user == problem.assigned_developer) or (team and team.leader == request.user)
    if not is_authorized_dev and not request.user.is_staff:
        django_messages.error(request, "Only the assigned developer/team lead can submit a milestone.")
        return redirect('problems:milestones', pk=pk)

    repo_url = request.POST.get('github_repo_url', '').strip() or problem.github_repo_url
    if not repo_url:
        django_messages.error(request, "A GitHub repository URL is required before submitting a milestone.")
        return redirect('problems:milestones', pk=pk)

    problem.github_repo_url = repo_url
    try:
        problem.full_clean(validate_unique=False)
    except _DjangoValidationError:
        django_messages.error(request, "Enter a valid GitHub repository URL, e.g. https://github.com/owner/repo")
        return redirect('problems:milestones', pk=pk)
    problem.save(update_fields=['github_repo_url'])

    milestone.note = request.POST.get('note', '')
    if request.FILES.get('attachment'):
        milestone.attachment = request.FILES['attachment']
    milestone.status = 'submitted'
    from django.utils import timezone as _tz
    milestone.submitted_at = _tz.now()
    milestone.save()

    sync_message = _enqueue_github_sync(milestone)

    from notifications.utils import notify
    notify(
        problem.poster,
        f"Milestone '{milestone.title}' on '{problem.title}' was submitted for your review.",
        subject=f"AfriSolve Hub: Milestone submitted on '{problem.title}'",
    )

    # Give admins an automatic receipt too — the repo link and requirements
    # note are included right in the notification so there's a record they
    # were received, without an admin having to go looking for them.
    from users.models import CustomUser
    admin_message = (
        f"{request.user.username} submitted milestone '{milestone.title}' on '{problem.title}' "
        f"for review. GitHub repo: {repo_url}."
    )
    if milestone.note:
        admin_message += f" Note: {milestone.note}"
    for admin in CustomUser.objects.filter(role='admin'):
        notify(
            admin,
            admin_message,
            subject=f"AfriSolve Hub: Milestone submitted for review — '{problem.title}'",
        )

    if milestone.percentage_weight == 0:
        milestone.status = 'confirmed'
        milestone.confirmed_at = _tz.now()
        milestone.save(update_fields=['status', 'confirmed_at'])

        recipient = problem.assigned_developer
        if recipient:
            notify(
                recipient,
                f"Your milestone '{milestone.title}' on '{problem.title}' was automatically "
                f"confirmed — it carries no payment, so no review step was needed.",
                subject=f"AfriSolve Hub: Milestone auto-confirmed on '{problem.title}'",
            )
        release_message = _attempt_escrow_release(problem, milestone)
        django_messages.success(
            request,
            f"Milestone '{milestone.title}' submitted and auto-confirmed (0% weight — no payment involved). "
            f"{sync_message}{release_message}",
        )
    else:
        django_messages.success(request, f"Milestone '{milestone.title}' submitted for review. {sync_message}")

    return redirect('problems:milestones', pk=pk)


@login_required
@require_POST
def milestone_confirm_view(request, pk):
    """Poster or admin confirms a submitted milestone, releasing its share
    of the escrow (item 4). The GitHub sync itself already happened at
    submission time — confirming here is purely the payment-release gate."""
    problem = get_object_or_404(Problem, pk=pk)
    milestone = get_object_or_404(Milestone, pk=request.POST.get('milestone_id'), problem=problem)

    if request.user != problem.poster and not request.user.is_staff and request.user.role != 'admin':
        django_messages.error(request, "Only the project poster or an admin can confirm a milestone.")
        return redirect('problems:milestones', pk=pk)

    # 'awaiting_topup'/'transfer_failed' are retryable — the money/payout
    # situation may well have changed since the original block (topped up,
    # payout details added, a transient Paystack error resolved), and
    # otherwise there'd be no way to ever retry a stuck release at all.
    if milestone.status not in ('submitted', 'awaiting_topup', 'transfer_failed'):
        django_messages.error(request, "Only a submitted (or stuck/retryable) milestone can be confirmed.")
        return redirect('problems:milestones', pk=pk)

    from django.utils import timezone as _tz
    milestone.status = 'confirmed'
    milestone.confirmed_at = _tz.now()
    milestone.confirmed_by = request.user
    milestone.save()

    from notifications.utils import notify
    recipient = problem.assigned_developer
    if recipient:
        notify(
            recipient,
            f"Your milestone '{milestone.title}' on '{problem.title}' was confirmed.",
            subject=f"AfriSolve Hub: Milestone confirmed on '{problem.title}'",
        )

    release_message = _attempt_escrow_release(problem, milestone)

    django_messages.success(request, f"Milestone '{milestone.title}' confirmed.{release_message}")
    return redirect('problems:milestones', pk=pk)


@login_required
@require_POST
def milestone_propose_view(request, pk):
    """Developer/team-lead self-service: propose a NEW milestone (title +
    suggested % weight) and submit it in one step, since they're the one
    reporting the completed work. Still fully payment-gated — it lands in
    'submitted' status just like an admin-defined milestone, and the poster
    or an admin must confirm it before any escrow funds release. This is
    what lets a developer keep advancing their own progress without an
    admin having to pre-define every checkpoint."""
    import decimal
    from django.db.models import Sum
    from django.utils import timezone as _tz

    problem = get_object_or_404(Problem, pk=pk)

    team = get_problem_team(problem)
    is_authorized_dev = (request.user == problem.assigned_developer) or (team and team.leader == request.user)
    if not is_authorized_dev and not request.user.is_staff:
        django_messages.error(request, "Only the assigned developer/team lead can propose a milestone.")
        return redirect('problems:milestones', pk=pk)

    title = request.POST.get('title', '').strip()
    weight_raw = request.POST.get('percentage_weight', '').strip()
    try:
        weight = decimal.Decimal(weight_raw)
    except Exception:
        weight = None

    if not title or weight is None or weight <= 0:
        django_messages.error(request, "Enter a title and a positive percentage weight.")
        return redirect('problems:milestones', pk=pk)

    existing_total = problem.milestones.exclude(status='rejected').aggregate(
        total=Sum('percentage_weight')
    )['total'] or decimal.Decimal('0')
    if existing_total + weight > decimal.Decimal('100'):
        remaining = decimal.Decimal('100') - existing_total
        django_messages.error(
            request,
            f"Milestone weights can't exceed 100% total (already at {existing_total}%). "
            f"You have {remaining}% remaining to allocate.",
        )
        return redirect('problems:milestones', pk=pk)

    repo_url = request.POST.get('github_repo_url', '').strip() or problem.github_repo_url
    if not repo_url:
        django_messages.error(request, "A GitHub repository URL is required.")
        return redirect('problems:milestones', pk=pk)

    problem.github_repo_url = repo_url
    try:
        problem.full_clean(validate_unique=False)
    except _DjangoValidationError:
        django_messages.error(request, "Enter a valid GitHub repository URL, e.g. https://github.com/owner/repo")
        return redirect('problems:milestones', pk=pk)
    problem.save(update_fields=['github_repo_url'])

    order = problem.milestones.count()
    milestone = Milestone.objects.create(
        problem=problem, title=title, percentage_weight=weight, order=order,
        proposed_by=request.user, status='submitted', submitted_at=_tz.now(),
        note=request.POST.get('note', ''),
        attachment=request.FILES.get('attachment'),
    )

    sync_message = _enqueue_github_sync(milestone)

    from notifications.utils import notify
    notify(
        problem.poster,
        f"{request.user.username} proposed a new milestone '{title}' ({weight}% of the project) "
        f"on '{problem.title}' and submitted it for your review.",
        subject=f"AfriSolve Hub: New milestone proposed on '{problem.title}'",
    )
    from users.models import CustomUser
    admin_message = (
        f"{request.user.username} proposed and submitted a new milestone '{title}' "
        f"({weight}% of the project) on '{problem.title}'. GitHub repo: {repo_url}."
    )
    if milestone.note:
        admin_message += f" Note: {milestone.note}"
    for admin in CustomUser.objects.filter(role='admin'):
        notify(
            admin,
            admin_message,
            subject=f"AfriSolve Hub: Milestone proposed for review — '{problem.title}'",
        )

    django_messages.success(
        request,
        f"Milestone '{title}' proposed at {weight}% and submitted for review. {sync_message}",
    )
    return redirect('problems:milestones', pk=pk)


@login_required
@require_POST
def milestone_reject_view(request, pk):
    """Poster or admin declines a submitted milestone without paying it —
    needed now that developers can propose their own weights, so a poster
    who disagrees with a suggested percentage has a real way to say no
    instead of leaving it stuck in 'submitted' forever. Rejected milestones
    free up their weight budget for a corrected re-proposal."""
    problem = get_object_or_404(Problem, pk=pk)
    milestone = get_object_or_404(Milestone, pk=request.POST.get('milestone_id'), problem=problem)

    if request.user != problem.poster and not request.user.is_staff and request.user.role != 'admin':
        django_messages.error(request, "Only the project poster or an admin can reject a milestone.")
        return redirect('problems:milestones', pk=pk)

    if milestone.status != 'submitted':
        django_messages.error(request, "Only a submitted milestone can be rejected.")
        return redirect('problems:milestones', pk=pk)

    reason = request.POST.get('reason', '').strip()
    milestone.status = 'rejected'
    milestone.rejection_reason = reason
    milestone.save(update_fields=['status', 'rejection_reason'])

    from notifications.utils import notify
    proposer = milestone.proposed_by or problem.assigned_developer
    if proposer:
        message = f"Your milestone '{milestone.title}' on '{problem.title}' was not approved."
        if reason:
            message += f" Reason: {reason}"
        notify(
            proposer,
            message,
            subject=f"AfriSolve Hub: Milestone declined on '{problem.title}'",
        )

    django_messages.success(request, f"Milestone '{milestone.title}' rejected.")
    return redirect('problems:milestones', pk=pk)


# ──────────────────────────────────────────────
# Poster self-service pages — consolidated cross-project views so a poster
# doesn't have to open each project's chat/milestones page individually to
# find what needs their attention.
# ──────────────────────────────────────────────

@login_required
def poster_funding_list_view(request):
    """All of a poster's escrow agreements in one place, each with whatever
    action is actually available right now (accept terms, digitally agree,
    fund, top up) — the same state machine as the project chat page, just
    across every project instead of one at a time."""
    user = request.user
    if user.role != 'poster' and not user.is_staff:
        django_messages.error(request, "This page is for problem posters.")
        return redirect('dashboard')

    escrows = Escrow.objects.filter(
        problem__poster=user
    ).exclude(status='cancelled').select_related('problem').order_by('-created_at')

    return render(request, 'problems/poster_funding_list.html', {
        'escrows': escrows,
        'paystack_public_key': settings.PAYSTACK_PUBLIC_KEY,
    })


@login_required
def poster_pending_milestones_view(request):
    """Every milestone across all of a poster's projects that's actually
    waiting on them right now: submitted for review, stuck awaiting a
    top-up, or a payout that failed and can be retried."""
    user = request.user
    if user.role != 'poster' and not user.is_staff:
        django_messages.error(request, "This page is for problem posters.")
        return redirect('dashboard')

    milestones = Milestone.objects.filter(
        problem__poster=user,
        status__in=['submitted', 'awaiting_topup', 'transfer_failed'],
    ).select_related('problem').order_by('problem__title', 'order')

    return render(request, 'problems/poster_pending_milestones.html', {
        'milestones': milestones,
    })


@login_required
def poster_pending_proposals_view(request):
    """Every pending application across all of a poster's open problems, in
    one place. View-only: per FR-18, only administrators may approve or
    reject an application — this page exists so a poster can see who has
    applied without digging through each problem individually, not to
    bypass that admin-review step."""
    user = request.user
    if user.role != 'poster' and not user.is_staff:
        django_messages.error(request, "This page is for problem posters.")
        return redirect('dashboard')

    applications = Application.objects.filter(
        problem__poster=user, status='pending'
    ).select_related('problem', 'developer', 'team').order_by('-created_at')

    return render(request, 'problems/poster_pending_proposals.html', {
        'applications': applications,
    })


@login_required
def payment_history_view(request):
    """Escrow transaction ledger + agreement PDF links, scoped to whatever
    the viewing role should actually see: admins see every transaction,
    posters see the ones on their own projects (money they've paid out),
    developers see the ones on projects assigned to them (money they've
    earned)."""
    from django.core.paginator import Paginator

    user = request.user
    is_admin_viewer = user.is_staff or user.role == 'admin'

    transactions = EscrowTransaction.objects.select_related(
        'escrow', 'escrow__problem', 'milestone'
    ).filter(status='success').order_by('-created_at')

    if is_admin_viewer:
        escrows = Escrow.objects.exclude(status='cancelled')
    elif user.role == 'developer':
        transactions = transactions.filter(escrow__problem__assigned_developer=user)
        escrows = Escrow.objects.filter(problem__assigned_developer=user).exclude(status='cancelled')
    else:
        transactions = transactions.filter(escrow__problem__poster=user)
        escrows = Escrow.objects.filter(problem__poster=user).exclude(status='cancelled')

    escrows = escrows.select_related('problem').order_by('-created_at')

    paginator = Paginator(transactions, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(request, 'problems/payment_history.html', {
        'page_obj': page_obj,
        'escrows': escrows,
        'is_admin_viewer': is_admin_viewer,
    })
