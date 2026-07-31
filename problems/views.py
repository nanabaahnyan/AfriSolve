from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied
from .models import Problem, Application, ProgressUpdate, Message, EscrowAgreement, ProblemAttachment
from .serializers import ProblemSerializer, ApplicationSerializer, ProgressUpdateSerializer, MessageSerializer, EscrowAgreementSerializer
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
                raise Exception("Your Ghana Card must be verified by an admin before you can post problems.")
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
                raise Exception("Your Ghana Card must be verified by an admin before you can apply for problems.")

            team = serializer.validated_data.get('team')
            if team and (team.leader != self.request.user or team.status != 'active'):
                raise Exception("You can only apply on behalf of an active team you lead.")

            serializer.save(developer=self.request.user)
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

class ProgressUpdateCreateView(generics.CreateAPIView):
    queryset = ProgressUpdate.objects.all()
    serializer_class = ProgressUpdateSerializer
    permission_classes = [permissions.IsAuthenticated]

    def perform_create(self, serializer):
        try:
            problem = serializer.validated_data['problem']
            percentage = serializer.validated_data['percentage']
            if problem.assigned_developer != self.request.user and not self.request.user.is_staff:
                raise Exception("Only the assigned developer can update progress.")
            
            serializer.save(developer=self.request.user)

            # FR-31: notify the poster on every milestone update, in-app + email.
            from notifications.utils import notify
            notify(
                problem.poster,
                f"📊 Progress update on '{problem.title}': now at {percentage}%.",
                subject=f"AfriSolve Hub: Progress update on '{problem.title}'",
            )

            # If progress percentage is 100%, trigger the escrow completion review clock
            if percentage == 100:
                escrow = problem.escrow_agreements.filter(status='fully_funded').first()
                if escrow:
                    from django.utils import timezone
                    escrow.completed_at = timezone.now()
                    escrow.save()

                    # Create System Message in Chat
                    Message.objects.create(
                        problem=problem,
                        sender=self.request.user,
                        content="SYSTEM: Developer has marked the project as 100% Completed. The 7-day review period has started. Poster, please review the deliverables and Release Escrow or open a dispute."
                    )
        except Exception as e:
            raise PermissionDenied(str(e))

class ProgressUpdateListView(generics.ListAPIView):
    serializer_class = ProgressUpdateSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        problem_id = self.kwargs['problem_id']
        return ProgressUpdate.objects.filter(problem_id=problem_id).order_by('-created_at')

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
                        notify(
                            recipient,
                            f"💬 New message from {user.username} on '{problem.title}': {preview}",
                            subject=f"AfriSolve Hub: New message on '{problem.title}'",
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

            application.status = 'approved'
            application.save()

            # Update problem
            problem.status = 'assigned'
            problem.assigned_developer = application.developer
            problem.started_at = timezone.now()
            problem.save()

            # Reject other applications for this problem
            Application.objects.filter(problem=problem).exclude(id=application.id).update(status='rejected')

            notify(
                application.developer,
                f"🎉 Your application for '{problem.title}' has been approved! The project is now assigned to you.",
                subject="AfriSolve Hub: Application approved",
            )
            notify(
                problem.poster,
                f"👨‍💻 {application.developer.username} has been assigned to your project '{problem.title}'.",
                subject="AfriSolve Hub: Developer assigned",
            )
            if application.team:
                for membership in application.team.memberships.exclude(developer=application.developer):
                    notify(
                        membership.developer,
                        f"🎉 Your team '{application.team.name}' has been assigned to project '{problem.title}'!",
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
    serializer_class = EscrowAgreementSerializer
    permission_classes = [permissions.IsAuthenticated]

    def perform_create(self, serializer):
        problem_id = self.kwargs['problem_id']
        try:
            problem = Problem.objects.get(id=problem_id)
        except Problem.DoesNotExist:
            raise PermissionDenied("Project not found.")
            
        user = self.request.user
        
        # Access control: ONLY administrators / staff can propose the escrow agreement
        if not user.is_staff and user.role != 'admin':
            raise PermissionDenied("Only administrators can propose the escrow agreement.")
            
        # Check if active escrow already exists
        existing = EscrowAgreement.objects.filter(problem=problem).exclude(status='cancelled').first()
        if existing:
            raise PermissionDenied("An active escrow agreement already exists for this project.")
            
        agreed_cost = serializer.validated_data['agreed_cost']
        
        # Set status directly to 'agreed' since Admin sets this after mutual verbal agreement in chat
        escrow = serializer.save(
            problem=problem,
            proposed_by=user,
            status='agreed'
        )
        
        # Post a System Message in Chat
        Message.objects.create(
            problem=problem,
            sender=user,
            content=f"SYSTEM: Administrator {user.username} has established a Project Escrow Agreement with an agreed cost of {agreed_cost} GHS. Both parties can now deposit their 20% security deposit ({escrow.poster_deposit} GHS) to unlock the project."
        )


class EscrowAcceptView(generics.UpdateAPIView):
    queryset = EscrowAgreement.objects.all()
    serializer_class = EscrowAgreementSerializer
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, *args, **kwargs):
        escrow = self.get_object()
        user = request.user
        problem = escrow.problem
        
        # Must be the OTHER party in the project
        if user == escrow.proposed_by:
            return Response({"error": "You cannot accept your own proposed agreement."}, status=status.HTTP_400_BAD_REQUEST)
            
        if user != problem.poster and user != problem.assigned_developer and not user.is_staff:
            return Response({"error": "Unauthorized to accept this escrow."}, status=status.HTTP_403_FORBIDDEN)
            
        if escrow.status != 'proposed':
            return Response({"error": f"Escrow is in {escrow.status} state and cannot be accepted."}, status=status.HTTP_400_BAD_REQUEST)
            
        escrow.status = 'agreed'
        escrow.save()
        
        # Post System Message in Chat
        Message.objects.create(
            problem=problem,
            sender=user,
            content=f"SYSTEM: {user.username} accepted the Escrow Agreement! Both parties can now deposit their 20% security deposit ({escrow.poster_deposit} GHS) to unlock the work."
        )
        
        return Response(EscrowAgreementSerializer(escrow).data)


class EscrowAgreeView(generics.UpdateAPIView):
    """FR-25: each party ticks a digital-consent checkbox before they may pay."""
    queryset = EscrowAgreement.objects.all()
    serializer_class = EscrowAgreementSerializer
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, *args, **kwargs):
        from django.utils import timezone

        escrow = self.get_object()
        user = request.user
        problem = escrow.problem

        team = get_problem_team(problem)
        authorized_dev_payer = team.leader if team else problem.assigned_developer

        if user == problem.poster:
            escrow.poster_agreed = True
            escrow.poster_agreed_at = timezone.now()
        elif user == authorized_dev_payer:
            escrow.developer_agreed = True
            escrow.developer_agreed_at = timezone.now()
        else:
            return Response({"error": "Unauthorized to agree to this escrow."}, status=status.HTTP_403_FORBIDDEN)

        escrow.save()
        return Response(EscrowAgreementSerializer(escrow).data)


class EscrowVerifyPaymentView(generics.UpdateAPIView):
    queryset = EscrowAgreement.objects.all()
    serializer_class = EscrowAgreementSerializer
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, *args, **kwargs):
        escrow = self.get_object()
        user = request.user
        problem = escrow.problem
        reference = request.data.get('reference')

        if not reference:
            return Response({"error": "Paystack payment reference is required."}, status=status.HTTP_400_BAD_REQUEST)

        is_poster = (user == problem.poster)

        # Determine who is the authorised developer-side payer.
        # For a team project that is the Team Lead; for a solo project it is the assigned developer.
        team = get_problem_team(problem)
        if team:
            authorized_dev_payer = team.leader
        else:
            authorized_dev_payer = problem.assigned_developer

        is_authorized_dev_payer = (user == authorized_dev_payer)

        if not is_poster and not is_authorized_dev_payer and not user.is_staff:
            if team and user != problem.assigned_developer:
                # Give a clear message to regular team members
                from teams.models import TeamMembership
                if TeamMembership.objects.filter(team=team, developer=user).exists():
                    return Response(
                        {"error": f"Only the Team Lead ({team.leader.username}) can pay the developer security deposit."},
                        status=status.HTTP_403_FORBIDDEN
                    )
            return Response({"error": "Unauthorized to verify payments for this project."}, status=status.HTTP_403_FORBIDDEN)

        # FR-25: both parties MUST digitally agree to the Project Agreement before paying.
        if is_poster and not escrow.poster_agreed:
            return Response({"error": "You must digitally agree to the Project Agreement (see the PDF download) before paying."}, status=status.HTTP_400_BAD_REQUEST)
        if is_authorized_dev_payer and not escrow.developer_agreed:
            return Response({"error": "You must digitally agree to the Project Agreement (see the PDF download) before paying."}, status=status.HTTP_400_BAD_REQUEST)

        # Amount calculation
        expected_deposit = escrow.poster_deposit if is_poster else escrow.developer_deposit

        from .paystack import verify_paystack_payment
        verification = verify_paystack_payment(reference, expected_deposit)

        if not verification.get('status'):
            return Response({"error": verification.get('message', 'Paystack payment verification failed.')}, status=status.HTTP_400_BAD_REQUEST)

        # Update model based on roles
        if is_poster:
            if escrow.poster_paid:
                return Response({"message": "Poster deposit already verified.", "escrow": EscrowAgreementSerializer(escrow).data})
            escrow.poster_paid = True
            escrow.poster_tx_ref = reference
        elif is_authorized_dev_payer:
            if escrow.developer_paid:
                return Response({"message": "Developer deposit already verified.", "escrow": EscrowAgreementSerializer(escrow).data})
            escrow.developer_paid = True
            escrow.developer_tx_ref = reference
            
        # Adjust Status
        if escrow.poster_paid and escrow.developer_paid:
            escrow.status = 'fully_funded'
            # Update problem status to assigned, lock it
            problem.status = 'assigned'
            problem.save()
            system_msg = f"SYSTEM: Escrow is FULLY FUNDED (40% total deposit paid)! Work is officially unlocked and active."
        else:
            escrow.status = 'partially_funded'
            system_msg = f"SYSTEM: {user.username} has deposited their 20% security deposit ({expected_deposit} GHS)."
            
        escrow.save()
        
        # Post system chat message
        Message.objects.create(
            problem=problem,
            sender=user,
            content=system_msg
        )
        
        # Create a notification for the other user
        from notifications.utils import notify
        other_user = problem.assigned_developer if is_poster else problem.poster
        if other_user:
            notify(
                other_user,
                f"Escrow payment update for project '{problem.title}': {system_msg}",
                subject="AfriSolve Hub: Escrow payment update",
            )
        
        return Response(EscrowAgreementSerializer(escrow).data)


class EscrowReleaseView(generics.UpdateAPIView):
    """FR-32: the poster's sign-off on delivery. Per SRS design constraint
    2.5 ("admin-mediated escrow release always") and FR-33, this does NOT
    move any money itself — it flags the escrow for an admin to actually
    release via EscrowAdminReleaseView below."""
    queryset = EscrowAgreement.objects.all()
    serializer_class = EscrowAgreementSerializer
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, *args, **kwargs):
        escrow = self.get_object()
        user = request.user
        problem = escrow.problem

        # Only the problem poster or admin can sign off on delivery
        if user != problem.poster and not user.is_staff:
            return Response({"error": "Only the project poster can approve delivery."}, status=status.HTTP_403_FORBIDDEN)

        if escrow.status != 'fully_funded':
            return Response({"error": "Only fully funded escrows can be approved for release."}, status=status.HTTP_400_BAD_REQUEST)

        from django.utils import timezone
        escrow.status = 'pending_release'
        escrow.poster_signed_off_at = timezone.now()
        escrow.save()

        # Post system message
        Message.objects.create(
            problem=problem,
            sender=user,
            content=f"SYSTEM: {user.username} approved the deliverables. An AfriSolve administrator has been notified to release the developer's escrowed deposit."
        )

        # FR-33: notify admins to release the escrowed funds.
        from notifications.utils import notify
        from users.models import CustomUser
        for admin in CustomUser.objects.filter(role='admin'):
            notify(
                admin,
                f"✅ {user.username} approved delivery on '{problem.title}'. Please release the developer's escrowed deposit.",
                subject="AfriSolve Hub: Escrow release needed",
            )

        return Response(EscrowAgreementSerializer(escrow).data)


class EscrowAdminReleaseView(generics.UpdateAPIView):
    """FR-33/FR-28: admin-triggered release of the developer's 20% deposit
    (net of the platform fee) via the real Paystack Transfer API, once the
    poster has signed off on delivery (EscrowReleaseView, FR-32)."""
    queryset = EscrowAgreement.objects.all()
    serializer_class = EscrowAgreementSerializer
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, *args, **kwargs):
        escrow = self.get_object()
        user = request.user
        problem = escrow.problem

        if not user.is_staff and user.role != 'admin':
            return Response({"error": "Only administrators can release escrow funds."}, status=status.HTTP_403_FORBIDDEN)

        if escrow.status != 'pending_release':
            return Response({"error": "This escrow is not awaiting release."}, status=status.HTTP_400_BAD_REQUEST)

        if not problem.assigned_developer:
            return Response({"error": "No assigned developer to receive the payout."}, status=status.HTTP_400_BAD_REQUEST)

        dev_net = escrow.net_payout(escrow.developer_deposit)

        from .paystack import transfer_forfeited_funds
        result = transfer_forfeited_funds(
            problem.assigned_developer, dev_net, f"Escrow release payout for project '{problem.title}'"
        )
        if not result.get('status'):
            return Response({"error": result.get('message', 'Transfer failed.')}, status=status.HTTP_400_BAD_REQUEST)

        from django.utils import timezone
        escrow.dev_payout_transfer_ref = result.get('transfer_code')
        escrow.status = 'completed'
        escrow.completed_at = timezone.now()
        escrow.save()

        problem.status = 'completed'
        problem.save()

        Message.objects.create(
            problem=problem,
            sender=user,
            content=f"SYSTEM: Administrator {user.username} released the escrow. The developer's 20% security deposit ({dev_net} GHS after the {escrow.platform_fee_percent}% platform fee) has been transferred. Poster, please pay the remaining 80% balance ({float(escrow.agreed_cost) * 0.8} GHS) to finish the contract."
        )

        from notifications.utils import notify
        notify(
            problem.assigned_developer,
            f"Congratulations! Your escrow payout ({dev_net} GHS after fees) for '{problem.title}' has been released.",
            subject="AfriSolve Hub: Escrow released",
        )
        notify(
            problem.poster,
            f"The escrow for '{problem.title}' has been released to the developer by an administrator.",
            subject="AfriSolve Hub: Escrow released",
        )

        return Response(EscrowAgreementSerializer(escrow).data)


class EscrowDisputeView(generics.UpdateAPIView):
    queryset = EscrowAgreement.objects.all()
    serializer_class = EscrowAgreementSerializer
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, *args, **kwargs):
        escrow = self.get_object()
        user = request.user
        problem = escrow.problem
        
        # Either developer or poster can dispute
        if user != problem.poster and user != problem.assigned_developer and not user.is_staff:
            return Response({"error": "Unauthorized to dispute this project."}, status=status.HTTP_403_FORBIDDEN)
            
        if escrow.status not in ['fully_funded', 'partially_funded']:
            return Response({"error": "Cannot dispute an inactive or completed escrow."}, status=status.HTTP_400_BAD_REQUEST)
            
        escrow.status = 'disputed'
        escrow.save()
        
        # Post system message
        Message.objects.create(
            problem=problem,
            sender=user,
            content=f"SYSTEM: A dispute has been filed by {user.username} regarding this project. Escrow funds are frozen. An AfriSolve administrator will investigate and contact both parties."
        )

        return Response(EscrowAgreementSerializer(escrow).data)


class EscrowQuitView(generics.UpdateAPIView):
    """FR-26/27: a party reports quitting/abandoning the project. This flags
    the escrow for admin review; the deposit transfer itself is a separate,
    manually-triggered admin action (FR-43, see EscrowForfeitView)."""
    queryset = EscrowAgreement.objects.all()
    serializer_class = EscrowAgreementSerializer
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, *args, **kwargs):
        escrow = self.get_object()
        user = request.user
        problem = escrow.problem
        reason = request.data.get('reason', '').strip() or 'No reason given.'

        team = get_problem_team(problem)
        authorized_dev_payer = team.leader if team else problem.assigned_developer

        if user == problem.poster:
            quitting_party = 'poster'
        elif user == authorized_dev_payer:
            quitting_party = 'developer'
        else:
            return Response({"error": "Only the poster or the assigned developer/team lead can report quitting."}, status=status.HTTP_403_FORBIDDEN)

        if escrow.status not in ['agreed', 'partially_funded', 'fully_funded']:
            return Response({"error": f"Cannot quit an escrow in '{escrow.status}' state."}, status=status.HTTP_400_BAD_REQUEST)

        escrow.forfeited_party = quitting_party
        escrow.forfeit_reason = reason
        escrow.status = 'disputed'
        escrow.save()

        Message.objects.create(
            problem=problem,
            sender=user,
            content=f"SYSTEM: {user.username} has reported quitting/cancelling this project. An administrator will review and process forfeiture of the {quitting_party}'s 20% deposit to the other party."
        )

        from notifications.utils import notify
        from users.models import CustomUser
        for admin in CustomUser.objects.filter(role='admin'):
            notify(
                admin,
                f"⚠️ {user.username} reported quitting on project '{problem.title}'. Forfeiture of the {quitting_party}'s deposit needs review.",
                subject="AfriSolve Hub: Forfeiture review needed",
            )

        return Response(EscrowAgreementSerializer(escrow).data)


class EscrowForfeitView(generics.UpdateAPIView):
    """FR-43: admin manually triggers the Paystack Transfer payout of a
    forfeited deposit to the remaining party."""
    queryset = EscrowAgreement.objects.all()
    serializer_class = EscrowAgreementSerializer
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, *args, **kwargs):
        escrow = self.get_object()
        user = request.user
        problem = escrow.problem

        if not user.is_staff and user.role != 'admin':
            return Response({"error": "Only administrators can process forfeiture transfers."}, status=status.HTTP_403_FORBIDDEN)

        if not escrow.forfeited_party:
            return Response({"error": "No forfeiture has been reported for this escrow."}, status=status.HTTP_400_BAD_REQUEST)
        if escrow.forfeit_transfer_ref:
            return Response({"error": "Forfeiture has already been processed."}, status=status.HTTP_400_BAD_REQUEST)

        quitting_party = escrow.forfeited_party
        if quitting_party == 'developer':
            if not escrow.developer_paid:
                return Response({"error": "Developer never paid their deposit — nothing to forfeit."}, status=status.HTTP_400_BAD_REQUEST)
            forfeited_amount = escrow.developer_deposit
            recipient = problem.poster
        else:
            if not escrow.poster_paid:
                return Response({"error": "Poster never paid their deposit — nothing to forfeit."}, status=status.HTTP_400_BAD_REQUEST)
            forfeited_amount = escrow.poster_deposit
            recipient = problem.assigned_developer
            if not recipient:
                return Response({"error": "No assigned developer to receive the transfer."}, status=status.HTTP_400_BAD_REQUEST)

        net_amount = escrow.net_payout(forfeited_amount)

        from .paystack import transfer_forfeited_funds
        result = transfer_forfeited_funds(recipient, net_amount, f"Forfeiture payout for project '{problem.title}'")
        if not result.get('status'):
            return Response({"error": result.get('message', 'Transfer failed.')}, status=status.HTTP_400_BAD_REQUEST)

        from django.utils import timezone
        escrow.forfeit_transfer_ref = result.get('transfer_code')
        escrow.status = f'forfeited_by_{quitting_party}'
        escrow.completed_at = timezone.now()
        escrow.save()

        problem.status = 'completed'
        problem.save()

        from notifications.utils import notify
        notify(
            recipient,
            f"💸 The {quitting_party}'s forfeited 20% deposit ({net_amount} GHS after the {escrow.platform_fee_percent}% platform fee) has been transferred to you for project '{problem.title}'.",
            subject="AfriSolve Hub: Forfeiture payout processed",
        )

        Message.objects.create(
            problem=problem,
            sender=user,
            content=f"SYSTEM: Administrator {user.username} processed the forfeiture. {net_amount} GHS transferred to {recipient.username}."
        )

        return Response(EscrowAgreementSerializer(escrow).data)


class EscrowActiveView(generics.GenericAPIView):
    serializer_class = EscrowAgreementSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, problem_id):
        try:
            problem = Problem.objects.select_related('poster', 'assigned_developer').get(id=problem_id)
        except Problem.DoesNotExist:
            return Response({"error": "Project not found."}, status=status.HTTP_404_NOT_FOUND)

        user = request.user
        if not is_authorized_for_chat(problem, user):
            return Response({"error": "Unauthorized to view escrow details."}, status=status.HTTP_403_FORBIDDEN)

        escrow = EscrowAgreement.objects.filter(problem=problem).exclude(status='cancelled').first()
        if not escrow:
            return Response(None, status=status.HTTP_200_OK)

        return Response(EscrowAgreementSerializer(escrow).data)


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
from django.db.models import Q
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST as _require_POST_webhook

# Our client generates references shaped like escrow_<id>_<party>_<...>
# so the webhook (which has no other link back to our escrow rows, since we
# don't call Paystack's Initialize Transaction endpoint server-side) can
# identify which deposit a given charge.success event belongs to.
_PAYSTACK_REF_PATTERN = _re.compile(r'^escrow_(\d+)_(poster|developer)_')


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

    escrow_id, party = match.group(1), match.group(2)
    escrow = EscrowAgreement.objects.filter(id=escrow_id).first()
    if not escrow:
        return HttpResponse(status=200)

    # NFR-11: idempotent — ignore a reference that's already been recorded,
    # including reuse against a different escrow (replay protection).
    already_used = EscrowAgreement.objects.filter(
        Q(poster_tx_ref=reference) | Q(developer_tx_ref=reference)
    ).exclude(id=escrow.id).exists()
    if already_used:
        return HttpResponse(status=200)

    expected_deposit = escrow.poster_deposit if party == 'poster' else escrow.developer_deposit
    if abs(amount_ghs - float(expected_deposit)) > 0.5:
        return HttpResponse(status=200)

    if party == 'poster':
        if escrow.poster_paid:
            return HttpResponse(status=200)
        escrow.poster_paid = True
        escrow.poster_tx_ref = reference
    else:
        if escrow.developer_paid:
            return HttpResponse(status=200)
        escrow.developer_paid = True
        escrow.developer_tx_ref = reference

    if escrow.poster_paid and escrow.developer_paid:
        escrow.status = 'fully_funded'
        escrow.problem.status = 'assigned'
        escrow.problem.save()
    else:
        escrow.status = 'partially_funded'
    escrow.save()

    Message.objects.create(
        problem=escrow.problem,
        sender=escrow.proposed_by,
        content=f"SYSTEM: Payment confirmed via Paystack webhook for the {party} deposit ({expected_deposit} GHS)."
    )

    return HttpResponse(status=200)


# ──────────────────────────────────────────────
# Template (SSR) Views
# ──────────────────────────────────────────────
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST
from django.contrib import messages as django_messages


def problem_list_view(request):
    # FR-10: the public board only shows unassigned problems.
    category = request.GET.get('category', '')
    location = request.GET.get('location', '')
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')

    problems = Problem.objects.filter(status='open').order_by('-created_at')

    if category and category != 'All Categories':
        problems = problems.filter(category=category)
    if location:
        problems = problems.filter(location__icontains=location)
    if date_from:
        problems = problems.filter(created_at__date__gte=date_from)
    if date_to:
        problems = problems.filter(created_at__date__lte=date_to)

    return render(request, 'problems/list.html', {
        'problems': problems,
        'selected_category': category,
        'selected_location': location,
        'date_from': date_from,
        'date_to': date_to,
        'categories': ['Health & Environment', 'Commerce', 'Education & Transport', 'Agriculture', 'Other'],
    })


@login_required
def escrow_agreement_pdf_view(request, escrow_id):
    """FR-25: downloadable PDF Project Agreement."""
    from django.http import HttpResponse
    escrow = get_object_or_404(EscrowAgreement, id=escrow_id)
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
            django_messages.error(request, 'Your Ghana Card must be verified by an admin before you can apply for problems.')
        else:
            estimated_duration = request.POST.get('estimated_duration', '')
            message = request.POST.get('message', '')
            team_id = request.POST.get('team_id')

            team = None
            if team_id:
                from teams.models import Team
                team = Team.objects.filter(id=team_id, leader=user, status='active').first()
                if not team:
                    django_messages.error(request, 'You can only apply on behalf of an active team you lead.')
                    return redirect('problems:detail', pk=pk)

            if estimated_duration:
                Application.objects.create(
                    problem=problem,
                    developer=user,
                    team=team,
                    estimated_duration=estimated_duration,
                    message=message,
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
    escrow = EscrowAgreement.objects.filter(problem=problem).exclude(status='cancelled').first()

    can_pay_dev_deposit = False
    if team_info:
        can_pay_dev_deposit = team_info.get('current_user_is_team_lead', False)
    elif problem.assigned_developer:
        can_pay_dev_deposit = (user == problem.assigned_developer)

    return render(request, 'problems/chat.html', {
        'problem': problem,
        'chat_messages': chat_messages,
        'escrow': escrow,
        'is_poster': is_poster,
        'team_info': team_info,
        'can_pay_dev_deposit': can_pay_dev_deposit,
        'is_admin': user.is_staff or getattr(user, 'role', '') == 'admin',
        'paystack_public_key': settings.PAYSTACK_PUBLIC_KEY,
    })


@login_required
def problem_post_view(request):
    if request.method == 'POST':
        title = request.POST.get('title', '').strip()
        category = request.POST.get('category', '').strip()
        location = request.POST.get('location', '').strip()
        description = request.POST.get('description', '').strip()
        business_impact = request.POST.get('business_impact', '').strip()

        if not (title and category and description):
            django_messages.error(request, 'Title, category, and description are required.')
        elif request.user.role != 'poster' and not request.user.is_staff:
            django_messages.error(request, 'Only Posters can submit problems.')
        elif not request.user.is_verified and not request.user.is_staff:
            django_messages.error(request, 'Your Ghana Card must be verified by an admin before you can post problems.')
        else:
            problem = Problem.objects.create(
                title=title,
                category=category,
                location=location,
                description=description,
                business_impact=business_impact,
                poster=request.user,
            )
            for f in request.FILES.getlist('attachments'):
                ProblemAttachment.objects.create(problem=problem, file=f)
            django_messages.success(request, 'Problem posted successfully!')
            return redirect('dashboard')

    return render(request, 'problems/post.html', {
        'categories': ['Health & Environment', 'Commerce', 'Education & Transport', 'Agriculture', 'Other'],
    })


@login_required
@require_POST
def progress_create_view(request, pk=None):
    """Progress update endpoint supporting both standard HTML form POSTs and AJAX calls."""
    from django.http import JsonResponse
    problem_id = request.POST.get('problem')
    percentage = request.POST.get('percentage')
    note = request.POST.get('note', '')

    is_ajax = request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.POST.get('ajax') == 'true'

    try:
        problem = Problem.objects.get(id=problem_id)
        if problem.assigned_developer != request.user and not request.user.is_staff:
            if is_ajax:
                return JsonResponse({'error': 'Unauthorized'}, status=403)
            django_messages.error(request, 'Unauthorized to update progress for this project.')
            return redirect('dashboard')

        update = ProgressUpdate.objects.create(
            problem=problem,
            developer=request.user,
            percentage=int(percentage),
            note=note,
            attachment=request.FILES.get('attachment'),
        )

        from notifications.utils import notify
        notify(
            problem.poster,
            f"📊 Progress update on '{problem.title}': now at {update.percentage}%.",
            subject=f"AfriSolve Hub: Progress update on '{problem.title}'",
        )

        if int(percentage) == 100:
            escrow = problem.escrow_agreements.filter(status='fully_funded').first()
            if escrow:
                from django.utils import timezone
                escrow.completed_at = timezone.now()
                escrow.save()
                Message.objects.create(
                    problem=problem,
                    sender=request.user,
                    content="SYSTEM: Developer has marked the project as 100% Completed. The 7-day review period has started. Poster, please review the deliverables and Release Escrow or open a dispute."
                )

        if is_ajax:
            return JsonResponse({'success': True, 'percentage': update.percentage})
        
        django_messages.success(request, f"Progress successfully updated to {update.percentage}%!")
        return redirect('dashboard')

    except Exception as e:
        if is_ajax:
            return JsonResponse({'error': str(e)}, status=400)
        django_messages.error(request, f"Error updating progress: {str(e)}")
        return redirect('dashboard')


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

    return render(request, 'problems/milestones.html', {
        'problem': problem,
        'milestones': problem.milestones.all(),
        'is_developer_side': is_developer_side,
        'is_confirmer': is_confirmer,
    })


@login_required
@require_POST
def milestone_submit_view(request, pk):
    """Developer marks a milestone 'submitted'. A valid GitHub repo URL is
    required — either already set on the Problem, or provided in this
    submission, per item 3."""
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

    from notifications.utils import notify
    notify(
        problem.poster,
        f"📍 Milestone '{milestone.title}' on '{problem.title}' was submitted for your review.",
        subject=f"AfriSolve Hub: Milestone submitted on '{problem.title}'",
    )
    django_messages.success(request, f"Milestone '{milestone.title}' submitted for review.")
    return redirect('problems:milestones', pk=pk)


@login_required
@require_POST
def milestone_confirm_view(request, pk):
    """Poster or admin confirms a submitted milestone. Triggers the item 3
    GitHub sync task; item 4 hooks escrow release into this same action."""
    problem = get_object_or_404(Problem, pk=pk)
    milestone = get_object_or_404(Milestone, pk=request.POST.get('milestone_id'), problem=problem)

    if request.user != problem.poster and not request.user.is_staff and request.user.role != 'admin':
        django_messages.error(request, "Only the project poster or an admin can confirm a milestone.")
        return redirect('problems:milestones', pk=pk)

    if milestone.status != 'submitted':
        django_messages.error(request, "Only a submitted milestone can be confirmed.")
        return redirect('problems:milestones', pk=pk)

    from django.utils import timezone as _tz
    milestone.status = 'confirmed'
    milestone.confirmed_at = _tz.now()
    milestone.confirmed_by = request.user
    milestone.save()

    # The milestone confirmation itself must always succeed even if the
    # GitHub sync can't even be *enqueued* (no Celery worker/broker running
    # locally) — not just if the GitHub API call inside the task later fails.
    try:
        from .tasks import sync_milestone_github_task
        sync_milestone_github_task.delay(milestone.id)
        sync_message = "GitHub sync started."
    except Exception as exc:
        milestone.github_sync_status = 'failed'
        milestone.github_sync_error = f"Could not queue sync task: {exc}"
        milestone.save(update_fields=['github_sync_status', 'github_sync_error'])
        import logging
        logging.getLogger(__name__).warning("Could not enqueue GitHub sync for milestone %s: %s", milestone.id, exc)
        sync_message = "GitHub sync could not be started (see admin GitHub Sync Status to retry)."

    from notifications.utils import notify
    recipient = problem.assigned_developer
    if recipient:
        notify(
            recipient,
            f"✅ Your milestone '{milestone.title}' on '{problem.title}' was confirmed.",
            subject=f"AfriSolve Hub: Milestone confirmed on '{problem.title}'",
        )
    django_messages.success(request, f"Milestone '{milestone.title}' confirmed. {sync_message}")
    return redirect('problems:milestones', pk=pk)
