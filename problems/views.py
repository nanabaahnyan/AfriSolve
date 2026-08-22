from decimal import Decimal, InvalidOperation

from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied
from .models import Problem, Application, Message, Escrow, EscrowTransaction, ProblemAttachment, DeveloperRating, ATTACHMENT_EXTENSION_VALIDATOR, validate_attachment_size
from .serializers import ProblemSerializer, ApplicationSerializer, MessageSerializer, EscrowSerializer, DeveloperRatingSerializer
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


# Only the problems posted by the authenticated user.
class MyProblemsView(generics.ListAPIView):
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
            if team:
                if team.leader != self.request.user or team.status != 'active':
                    raise Exception("You can only apply on behalf of an active team you lead.")
                # A team must finish its current assignment first — independent of solo work its members do on the side.
                if Application.objects.filter(team=team, status='approved').exclude(problem__status='completed').exists():
                    raise Exception(f"Team '{team.name}' already has an active project — it must be completed before taking on another.")
            else:
                # A solo developer must finish their own active solo assignment first; team and solo work are tracked independently.
                if Application.objects.filter(developer=self.request.user, team__isnull=True, status='approved').exclude(problem__status='completed').exists():
                    raise Exception("You already have an active solo project — finish it before applying to another.")

            application = serializer.save(developer=self.request.user)

            # Notify the poster instead of relying on them to check the dashboard manually.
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
                        # In-app only — an email per chat message would be spammy for an active conversation.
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

            # Safety net for "finish one before another": multiple pending applications can exist before any is approved.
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

            # Auto-create a 0%-weight kickoff milestone so the developer can submit the GitHub repo link before admin defines real milestones.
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


# Poster rates an individual developer (solo assignee, or one team member) on a project
# they're actually assigned to. Upsert: re-submitting updates the existing rating rather
# than erroring or duplicating, so a poster can revise their score as work progresses.
class RateDeveloperView(generics.CreateAPIView):
    serializer_class = DeveloperRatingSerializer
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, *args, **kwargs):
        problem = Problem.objects.filter(id=kwargs['problem_id']).first()
        if not problem:
            return Response({"error": "Project not found."}, status=status.HTTP_404_NOT_FOUND)

        user = request.user
        if user != problem.poster:
            return Response({"error": "Only the poster who owns this project can rate its developers."}, status=status.HTTP_403_FORBIDDEN)

        if not problem.assigned_developer:
            return Response({"error": "This project has no assigned developer yet."}, status=status.HTTP_400_BAD_REQUEST)

        developer = problem.assigned_developer.__class__.objects.filter(id=kwargs['developer_id']).first()
        if not developer:
            return Response({"error": "Developer not found."}, status=status.HTTP_404_NOT_FOUND)

        # Must actually be part of this project's assigned side — the solo developer,
        # or (team project) one of that team's members — not just any developer.
        participants = get_chat_participants(problem)
        if developer == problem.poster or developer not in participants:
            return Response({"error": "That developer isn't assigned to this project."}, status=status.HTTP_400_BAD_REQUEST)

        score = request.data.get('score')
        try:
            score = int(score)
        except (TypeError, ValueError):
            return Response({"error": "score must be an integer from 1 to 5."}, status=status.HTTP_400_BAD_REQUEST)
        if not (1 <= score <= 5):
            return Response({"error": "score must be between 1 and 5."}, status=status.HTTP_400_BAD_REQUEST)

        comment = (request.data.get('comment') or '').strip()

        rating, created = DeveloperRating.objects.update_or_create(
            problem=problem, developer=developer,
            defaults={'poster': user, 'score': score, 'comment': comment},
        )

        from notifications.utils import notify
        notify(
            developer,
            f"{user.username} {'rated' if created else 'updated their rating for'} you {score}/5 on '{problem.title}'.",
            subject="AfriSolve Hub: New rating on your work",
        )

        return Response(DeveloperRatingSerializer(rating).data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


# Admin sets the agreed cost and whether the poster funds 70% or 100% upfront; the developer pays nothing.
class EscrowProposeView(generics.CreateAPIView):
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

        # Keeps the Problem's displayed budget in sync — otherwise admin list views show "—" even after a cost is set.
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


# Kept for API completeness (a non-admin-initiated 'proposed' state) — in practice EscrowProposeView sets 'agreed' directly.
class EscrowAcceptView(generics.UpdateAPIView):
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


# FR-25: each party ticks a digital-consent checkbox before the poster may pay; developer_agreed is consent-to-terms only, no deposit owed.
class EscrowAgreeView(generics.UpdateAPIView):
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


# Handles both the poster's initial deposit and, when 'awaiting_topup', the remaining-balance top-up; only the poster ever funds escrow.
class EscrowVerifyPaymentView(generics.UpdateAPIView):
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


# FR-26/27: a party reports quitting; flags the escrow for admin review, payout/refund is a separate manual admin action (EscrowForfeitView).
class EscrowQuitView(generics.UpdateAPIView):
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


# FR-43: admin triggers payout of the remaining balance — to the developer if the poster quit, or back to the poster if the developer quit.
class EscrowForfeitView(generics.UpdateAPIView):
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


# Team context for a project's assigned-developer side; frontend uses it to decide who sees the payment button and who can chat.
class EscrowTeamInfoView(generics.GenericAPIView):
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


# Paystack webhook (NFR-06/FR-24) — authoritative, signature-verified payment confirmation, independent of the client verify call above.
import hmac
import hashlib
import json
import re as _re
from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST as _require_POST_webhook

# References are shaped escrow_<id>_<type>_<...> so the webhook (no other link back to our escrow rows) can identify the deposit/topup.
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

    # NFR-11: idempotent — ignore a reference already recorded (replay protection).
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


# Template (SSR) Views
import logging
from django import forms
from django.db.models import Q
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import JsonResponse
from django.template.loader import render_to_string
from django.views.decorators.http import require_POST
from django.contrib import messages as django_messages

logger = logging.getLogger(__name__)


# FR-10: the public board only shows unassigned problems; one search box covers title, description, and location.
def problem_list_view(request):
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


# FR-25: downloadable PDF Project Agreement.
@login_required
def escrow_agreement_pdf_view(request, escrow_id):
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
                # A team must finish its current assignment first — independent of solo work its members do on the side.
                if Application.objects.filter(team=team, status='approved').exclude(problem__status='completed').exists():
                    django_messages.error(request, f"Team '{team.name}' already has an active project — it must be completed before taking on another.")
                    blocked = True
            else:
                # A solo developer must finish their own active solo assignment first; team and solo work are tracked independently.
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

    # Identifies who can act on the dev side (agree/quit) — team lead for a team project, or the solo assigned developer.
    is_dev_side_authorized = False
    if team_info:
        is_dev_side_authorized = team_info.get('current_user_is_team_lead', False)
    elif problem.assigned_developer:
        is_dev_side_authorized = (user == problem.assigned_developer)

    is_admin = user.is_staff or getattr(user, 'role', '') == 'admin'

    # Ratings: poster sees an editable card per assigned developer (solo, or every
    # team member); the developer sees their own received rating on this project;
    # admin sees the full list for oversight. Built from DeveloperRating rows keyed
    # by developer id so template lookups don't need extra queries per row.
    existing_ratings = {r.developer_id: r for r in DeveloperRating.objects.filter(problem=problem).select_related('developer', 'poster')}
    ratable_developers = []
    if problem.assigned_developer:
        for dev in sorted(get_chat_participants(problem) - {problem.poster}, key=lambda u: u.username):
            ratable_developers.append({'user': dev, 'rating': existing_ratings.get(dev.id)})

    return render(request, 'problems/chat.html', {
        'problem': problem,
        'chat_messages': chat_messages,
        'escrow': escrow,
        'is_poster': is_poster,
        'team_info': team_info,
        'is_dev_side_authorized': is_dev_side_authorized,
        'is_admin': is_admin,
        'paystack_public_key': settings.PAYSTACK_PUBLIC_KEY,
        'ratable_developers': ratable_developers,
        'my_rating': existing_ratings.get(user.id) if not is_poster else None,
        'all_ratings': existing_ratings.values() if is_admin else None,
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

        image = request.FILES.get('image')
        if image:
            # Same check a ModelForm's ImageField would run (Pillow-verified, not just extension/content-type) —
            # this view builds the Problem directly via .create() rather than a form, so it has to run explicitly.
            try:
                forms.ImageField().clean(image)
            except DjangoValidationError:
                django_messages.error(request, 'That file is not a valid image. Please upload a JPEG, PNG, or similar image file.')
                return render(request, 'problems/post.html', {
                    'categories': ['Health & Environment', 'Commerce', 'Education & Transport', 'Agriculture', 'Other'],
                })

        # Same reasoning as the image check above — validate every attachment before creating
        # anything, so a bad file rejects the whole submission instead of leaving a half-saved problem.
        attachment_files = request.FILES.getlist('attachments')
        for f in attachment_files:
            try:
                ATTACHMENT_EXTENSION_VALIDATOR(f)
                validate_attachment_size(f)
            except DjangoValidationError as exc:
                django_messages.error(request, f"Attachment '{f.name}' was rejected: {exc.messages[0]}")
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
            try:
                problem = Problem.objects.create(
                    title=title,
                    category=category,
                    location=location,
                    description=description,
                    business_impact=business_impact,
                    budget=budget,
                    image=image,
                    poster=request.user,
                )
            except Exception as exc:
                logger.error("Problem creation failed (likely a bad image upload rejected by storage): %s", exc)
                django_messages.error(request, 'Could not save your problem — the uploaded image could not be processed. Please try a different image.')
                return render(request, 'problems/post.html', {
                    'categories': ['Health & Environment', 'Commerce', 'Education & Transport', 'Agriculture', 'Other'],
                })
            for f in attachment_files:
                ProblemAttachment.objects.create(problem=problem, file=f)
            django_messages.success(request, 'Problem posted successfully!')
            return redirect('dashboard')

    return render(request, 'problems/post.html', {
        'categories': ['Health & Environment', 'Commerce', 'Education & Transport', 'Agriculture', 'Other'],
    })


# Milestones (item 3: GitHub sync, item 4: escrow release)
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


# Kicks off the fork-or-pull-latest task; never raises, since the caller's request must succeed even if enqueueing fails (no broker running).
def _enqueue_github_sync(milestone):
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


# Attempts the proportional escrow release for a confirmed milestone; no-op if the project has no escrow yet (e.g. the kickoff milestone).
def _attempt_escrow_release(problem, milestone):
    escrow = getattr(problem, 'escrow', None)
    if not escrow:
        return ""
    from .escrow_engine import release_milestone
    _released, release_msg = release_milestone(milestone)
    return f" {release_msg}"


@login_required
@require_POST
# Submitting (not confirming) triggers the GitHub sync; a 0%-weight milestone auto-confirms immediately since there's nothing financial to gate.
def milestone_submit_view(request, pk):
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
        attachment = request.FILES['attachment']
        try:
            ATTACHMENT_EXTENSION_VALIDATOR(attachment)
            validate_attachment_size(attachment)
        except _DjangoValidationError as exc:
            django_messages.error(request, f"Attachment rejected: {exc.messages[0]}")
            return redirect('problems:milestones', pk=pk)
        milestone.attachment = attachment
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

    # Automatic receipt to admins with the repo link/notes, so there's a record without them having to go looking.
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
# Poster or admin confirms a submitted milestone, releasing its escrow share; GitHub sync already happened at submission, this is purely the payment gate.
def milestone_confirm_view(request, pk):
    problem = get_object_or_404(Problem, pk=pk)
    milestone = get_object_or_404(Milestone, pk=request.POST.get('milestone_id'), problem=problem)

    if request.user != problem.poster and not request.user.is_staff and request.user.role != 'admin':
        django_messages.error(request, "Only the project poster or an admin can confirm a milestone.")
        return redirect('problems:milestones', pk=pk)

    # 'awaiting_topup'/'transfer_failed' are retryable — otherwise a stuck release could never be retried.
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
# Developer/team-lead self-service: propose a new milestone and submit it in one step; still fully payment-gated like an admin-defined one.
def milestone_propose_view(request, pk):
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

    attachment = request.FILES.get('attachment')
    if attachment:
        try:
            ATTACHMENT_EXTENSION_VALIDATOR(attachment)
            validate_attachment_size(attachment)
        except _DjangoValidationError as exc:
            django_messages.error(request, f"Attachment rejected: {exc.messages[0]}")
            return redirect('problems:milestones', pk=pk)

    order = problem.milestones.count()
    milestone = Milestone.objects.create(
        problem=problem, title=title, percentage_weight=weight, order=order,
        proposed_by=request.user, status='submitted', submitted_at=_tz.now(),
        note=request.POST.get('note', ''),
        attachment=attachment,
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
# Poster or admin declines a submitted milestone without paying it; rejected milestones free their weight budget for a corrected re-proposal.
def milestone_reject_view(request, pk):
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


# Poster self-service pages — consolidated cross-project views instead of opening each project's chat/milestones page individually.

# All of a poster's escrow agreements, each with whatever action is currently available — same state machine as the chat page, across every project.
@login_required
def poster_funding_list_view(request):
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
# Every milestone actually waiting on a confirmation decision: submitted, stuck awaiting top-up, or a retryable failed payout.
# Posters see only their own projects; admins/staff can also confirm on any poster's behalf, so they see every project's milestones.
def poster_pending_milestones_view(request):
    user = request.user
    is_admin_viewer = user.is_staff or user.role == 'admin'
    if user.role != 'poster' and not is_admin_viewer:
        django_messages.error(request, "This page is for problem posters.")
        return redirect('dashboard')

    milestones = Milestone.objects.filter(
        status__in=['submitted', 'awaiting_topup', 'transfer_failed'],
    )
    if not is_admin_viewer:
        milestones = milestones.filter(problem__poster=user)
    milestones = milestones.select_related('problem', 'problem__poster').order_by('problem__title', 'order')

    return render(request, 'problems/poster_pending_milestones.html', {
        'milestones': milestones,
        'is_admin_viewer': is_admin_viewer,
    })


@login_required
# Every pending application across a poster's open problems; view-only, since FR-18 reserves approve/reject for admins.
def poster_pending_proposals_view(request):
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
# Escrow transaction ledger + agreement PDF links, scoped by role: admins see everything, posters/developers see their own projects only.
def payment_history_view(request):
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
