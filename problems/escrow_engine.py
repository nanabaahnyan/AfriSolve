"""Item 4: escrow release math and money-movement, kept out of views.py so
the Decimal/rounding logic has one home. All monetary math uses Decimal with
ROUND_HALF_UP, per the requirement that released amounts round consistently
to the nearest pesewa and never exceed what's actually funded.
"""

import decimal

from django.db.models import Sum
from django.utils import timezone

from .models import Escrow, EscrowTransaction, Message, Milestone
from .paystack import transfer_funds


def _round(amount):
    return decimal.Decimal(str(amount)).quantize(decimal.Decimal('0.01'), rounding=decimal.ROUND_HALF_UP)


def _admin_users():
    from users.models import CustomUser
    return CustomUser.objects.filter(role='admin')


def release_milestone(milestone):
    """Attempts to release this milestone's proportional share of the escrow
    to the assigned developer. Never releases more than
    escrow.remaining_available() — if the milestone's share exceeds that
    (e.g. only 70% was funded and this pushes past it), the milestone and
    escrow are both flagged 'awaiting_topup' instead, per the "never release
    more than what's actually in escrow" requirement.

    Returns (released: bool, message: str).
    """
    problem = milestone.problem
    escrow = getattr(problem, 'escrow', None)
    if not escrow:
        return False, "This project has no escrow set up — nothing to release."

    release_amount = _round(escrow.agreed_cost * milestone.percentage_weight / decimal.Decimal('100'))

    if release_amount <= 0:
        # A 0%-weight milestone (e.g. the auto-created kickoff/repo-setup
        # checkpoint) has nothing to release. Confirming it moves no money
        # and must never trigger a real Paystack transfer of nothing, nor
        # count toward "all milestones confirmed -> project complete" below.
        return True, "This milestone carries 0% weight — nothing to release."

    if release_amount > escrow.remaining_available():
        milestone.status = 'awaiting_topup'
        milestone.save(update_fields=['status'])
        escrow.status = 'awaiting_topup'
        escrow.save(update_fields=['status'])

        from notifications.utils import notify
        notify(
            problem.poster,
            f"Milestone '{milestone.title}' on '{problem.title}' can't be released — only "
            f"{escrow.remaining_available()} GHS remains in escrow, {release_amount} GHS is due. "
            f"Please top up the remaining balance ({escrow.topup_amount()} GHS).",
            subject=f"AfriSolve Hub: Escrow top-up needed for '{problem.title}'",
        )
        return False, f"Awaiting remaining balance — top up {escrow.topup_amount()} GHS to release this milestone."

    recipient = problem.assigned_developer
    if not recipient:
        return False, "No assigned developer to receive the payout."

    if not recipient.paystack_recipient_code:
        milestone.status = 'awaiting_payout_details'
        milestone.save(update_fields=['status'])

        from notifications.utils import notify
        notify(
            recipient,
            f"Milestone '{milestone.title}' on '{problem.title}' was confirmed and "
            f"{release_amount} GHS is ready to release, but you haven't added your payout "
            f"details yet. Add them in Settings to receive this payment.",
            subject="AfriSolve Hub: Add your payout details to get paid",
        )
        notify(
            problem.poster,
            f"Milestone '{milestone.title}' on '{problem.title}' was confirmed — payment is "
            f"held until {recipient.username} adds their payout details. No action needed from you.",
            subject=f"AfriSolve Hub: Payout pending on '{problem.title}'",
        )
        return False, (
            f"{recipient.username} hasn't added payout details yet — {release_amount} GHS "
            f"is ready and will release automatically once they do."
        )

    net = escrow.net_payout(release_amount)
    result = transfer_funds(recipient, net, f"Milestone '{milestone.title}' release for '{problem.title}'")
    if not result.get('status'):
        # A real Paystack Transfer failure (bad recipient, insufficient
        # platform balance, API error, etc.) must never leave the milestone
        # silently stuck on whatever status it happened to have going in —
        # that's invisible to everyone and nothing will ever retry it again.
        failure_message = result.get('message', 'Transfer failed.')
        milestone.status = 'transfer_failed'
        milestone.save(update_fields=['status'])

        from notifications.utils import notify
        notify(
            problem.poster,
            f"The payout for milestone '{milestone.title}' on '{problem.title}' ({release_amount} GHS) "
            f"failed: {failure_message}. An admin has been notified to retry it.",
            subject=f"AfriSolve Hub: Payout failed on '{problem.title}'",
        )
        for admin in _admin_users():
            notify(
                admin,
                f"Payout of {release_amount} GHS to {recipient.username} for milestone "
                f"'{milestone.title}' on '{problem.title}' failed: {failure_message}. "
                f"Retry it from Manage Problems.",
                subject=f"AfriSolve Hub: Payout failed — action needed on '{problem.title}'",
            )
        return False, f"Payout failed: {failure_message}"

    EscrowTransaction.objects.create(
        escrow=escrow, milestone=milestone, type='release', amount=release_amount,
        paystack_reference=result.get('transfer_code'),
        notes=f"Net {net} GHS after {escrow.platform_fee_percent}% platform fee",
    )
    milestone.status = 'confirmed'
    milestone.save(update_fields=['status'])

    # Milestones are proposed piecemeal by the developer (not pre-defined to
    # total 100% upfront), so "no non-terminal milestones remain" does NOT
    # mean the project is done — it can just mean only 25% of the work has
    # been proposed as milestones *so far*, all of which happen to be
    # confirmed. The only correct completion signal is the confirmed
    # weight actually reaching 100%, mirroring Problem.current_progress's
    # own definition of progress (single source of truth for "done").
    confirmed_weight = problem.milestones.filter(status='confirmed').aggregate(
        total=Sum('percentage_weight')
    )['total'] or decimal.Decimal('0')
    all_confirmed = confirmed_weight >= decimal.Decimal('100')
    if all_confirmed or escrow.amount_released >= _round(escrow.agreed_cost):
        escrow.status = 'completed'
        escrow.completed_at = timezone.now()
        problem.status = 'completed'
        problem.save(update_fields=['status'])
    escrow.save()

    Message.objects.create(
        problem=problem, sender=recipient,
        content=f"SYSTEM: Milestone '{milestone.title}' released {release_amount} GHS "
                f"(net {net} GHS after fee) to the developer.",
    )
    from notifications.utils import notify
    notify(
        recipient,
        f"{net} GHS released for milestone '{milestone.title}' on '{problem.title}'.",
        subject=f"AfriSolve Hub: Milestone payout released",
    )
    return True, f"Released {release_amount} GHS (net {net} GHS) to the developer."


def attempt_pending_topup_releases(escrow):
    """After a top-up deposit, retries any milestones stuck in
    'awaiting_topup' in order, until funds run out again."""
    problem = escrow.problem
    blocked = problem.milestones.filter(status='awaiting_topup').order_by('order', 'id')
    for milestone in blocked:
        released, _ = release_milestone(milestone)
        if not released:
            break
    if not problem.milestones.filter(status='awaiting_topup').exists() and escrow.status == 'awaiting_topup':
        escrow.status = 'funded'
        escrow.save(update_fields=['status'])


def attempt_pending_payout_releases(user):
    """Called right after a developer saves their payout details — retries
    every milestone across every project they're waiting on, so the payout
    they just unblocked (and any others) releases immediately instead of
    waiting for someone else to happen to confirm another milestone later."""
    blocked = Milestone.objects.filter(
        status='awaiting_payout_details', problem__assigned_developer=user,
    ).select_related('problem').order_by('problem_id', 'order', 'id')
    for milestone in blocked:
        milestone.status = 'submitted'  # re-open so release_milestone can re-evaluate it
        milestone.save(update_fields=['status'])
        release_milestone(milestone)


def process_forfeiture(escrow, remaining):
    """Pays out (poster quit -> developer) or refunds (developer quit ->
    poster) the escrow's remaining un-released balance."""
    problem = escrow.problem
    quitting_party = escrow.forfeited_party

    if quitting_party == 'poster':
        recipient = problem.assigned_developer
        if not recipient:
            return False, "No assigned developer to receive the transfer."
        tx_type = 'forfeit'
        payout = escrow.net_payout(remaining)
        reason = f"Forfeiture payout for project '{problem.title}'"
    else:
        recipient = problem.poster
        tx_type = 'refund'
        payout = remaining
        reason = f"Refund for project '{problem.title}' (developer forfeited)"

    result = transfer_funds(recipient, payout, reason)
    if not result.get('status'):
        return False, result.get('message', 'Transfer failed.')

    EscrowTransaction.objects.create(
        escrow=escrow, type=tx_type, amount=remaining,
        paystack_reference=result.get('transfer_code'),
        notes=f"Paid out {payout} GHS" if tx_type == 'forfeit' else None,
    )
    escrow.status = f'forfeited_by_{quitting_party}'
    escrow.completed_at = timezone.now()
    escrow.save()

    problem.status = 'completed'
    problem.save(update_fields=['status'])

    Message.objects.create(
        problem=problem, sender=problem.poster,
        content=f"SYSTEM: Forfeiture processed. {payout} GHS transferred to {recipient.username}.",
    )
    from notifications.utils import notify
    notify(
        recipient,
        f"{payout} GHS from the escrow for '{problem.title}' has been transferred to you following forfeiture.",
        subject="AfriSolve Hub: Forfeiture payout processed",
    )
    return True, f"{payout} GHS transferred to {recipient.username}."


def auto_release_remaining(escrow):
    """Used by the check_escrows management command: releases whatever
    remains un-released in a funded escrow whose 7-day review window has
    expired without poster action."""
    remaining = escrow.remaining_available()
    if remaining <= 0:
        escrow.status = 'completed'
        escrow.completed_at = timezone.now()
        escrow.save()
        return True, "Nothing left to release."

    problem = escrow.problem
    recipient = problem.assigned_developer
    if not recipient:
        return False, "No assigned developer to receive the payout."

    net = escrow.net_payout(remaining)
    result = transfer_funds(recipient, net, f"Auto-released escrow balance for project '{problem.title}'")
    if not result.get('status'):
        return False, result.get('message', 'Transfer failed.')

    EscrowTransaction.objects.create(
        escrow=escrow, type='release', amount=remaining,
        paystack_reference=result.get('transfer_code'),
        notes=f"Auto-released after 7-day review window; net {net} GHS after fee",
    )
    escrow.status = 'completed'
    escrow.completed_at = timezone.now()
    escrow.save()

    problem.status = 'completed'
    problem.save(update_fields=['status'])
    return True, f"Auto-released {remaining} GHS (net {net} GHS) to the developer."
