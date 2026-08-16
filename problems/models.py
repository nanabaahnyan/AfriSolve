import decimal

from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Sum
from django.conf import settings

GITHUB_REPO_URL_VALIDATOR = RegexValidator(
    regex=r'^https://github\.com/[\w.\-]+/[\w.\-]+/?$',
    message="Enter a valid GitHub repository URL, e.g. https://github.com/owner/repo",
)


class Problem(models.Model):
    STATUS_CHOICES = (
        ('open', 'Open'),
        ('assigned', 'Assigned/Locked'),
        ('completed', 'Completed'),
    )

    title = models.CharField(max_length=255)
    category = models.CharField(max_length=100)
    description = models.TextField()
    location = models.CharField(max_length=255, blank=True, null=True)
    business_impact = models.TextField(blank=True, null=True)
    budget = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    image = models.ImageField(upload_to='problem_images/', blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='open')
    is_deleted = models.BooleanField(default=False)

    # Item 3: required before a milestone can be submitted for this project.
    github_repo_url = models.CharField(
        max_length=500, blank=True, null=True, validators=[GITHUB_REPO_URL_VALIDATOR]
    )
    poster = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='posted_problems')
    assigned_developer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='assigned_problems')
    started_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.title

    @property
    def current_progress(self):
        """Completed projects always read 100%, regardless of how the
        milestones/weights were defined. Otherwise, the live sum of
        confirmed Milestone weights — the sole progress-tracking model."""
        if self.status == 'completed':
            return 100

        confirmed_weight = self.milestones.filter(status='confirmed').aggregate(
            total=Sum('percentage_weight')
        )['total'] or 0
        return int(round(confirmed_weight))


class ProblemAttachment(models.Model):
    """Files attached to a problem at posting time (FR-09)."""
    problem = models.ForeignKey(Problem, on_delete=models.CASCADE, related_name='attachments')
    file = models.FileField(upload_to='problem_attachments/')
    uploaded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Attachment for {self.problem.title}"


class Application(models.Model):
    STATUS_CHOICES = (
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    )

    problem = models.ForeignKey(Problem, on_delete=models.CASCADE, related_name='applications')
    developer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='applications')
    # Set when a team leader applies on behalf of their whole team (FR-17).
    team = models.ForeignKey('teams.Team', on_delete=models.SET_NULL, null=True, blank=True, related_name='applications')
    estimated_duration = models.CharField(max_length=100)
    message = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        who = f"Team '{self.team.name}'" if self.team else self.developer.username
        return f"{who} -> {self.problem.title}"

class Message(models.Model):
    """Project-scoped chat between poster and the assigned developer/team."""
    problem = models.ForeignKey(Problem, on_delete=models.CASCADE, related_name='messages')
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='sent_messages')
    content = models.TextField(blank=True)
    attachment = models.FileField(upload_to='chat_attachments/', blank=True, null=True)
    reply_to = models.ForeignKey('self', null=True, blank=True, on_delete=models.SET_NULL, related_name='replies')
    created_at = models.DateTimeField(auto_now_add=True)
    is_read = models.BooleanField(default=False)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f"{self.sender.username} → {self.problem.title}: {self.content[:40]}"


class Escrow(models.Model):
    """Item 4: replaces the old 20%/20% split-deposit EscrowAgreement.

    The poster funds 70% or 100% of agreed_cost upfront; the developer pays
    nothing. Money is released progressively as Milestones are confirmed
    (see Milestone/EscrowTransaction and problems.escrow_engine), never more
    than what's actually funded. amount_funded/amount_released are computed
    properties (see below) — always summed live from EscrowTransaction rows,
    never hand-maintained counters that could drift from the ledger.
    """
    STATUS_CHOICES = (
        ('proposed', 'Proposed'),
        ('agreed', 'Agreed & Unfunded'),
        ('funded', 'Funded — Releasing by Milestone'),
        ('awaiting_topup', 'Awaiting Remaining Balance'),
        ('completed', 'Completed & Fully Released'),
        ('disputed', 'Disputed'),
        ('forfeited_by_developer', 'Forfeited by Developer'),
        ('forfeited_by_poster', 'Forfeited by Poster'),
        ('cancelled', 'Cancelled'),
    )
    FUNDING_PERCENT_CHOICES = ((70, '70% upfront'), (100, '100% upfront'))

    problem = models.OneToOneField(Problem, on_delete=models.CASCADE, related_name='escrow')
    agreed_cost = models.DecimalField(max_digits=12, decimal_places=2)
    funding_percent_choice = models.IntegerField(choices=FUNDING_PERCENT_CHOICES, default=100)

    status = models.CharField(max_length=25, choices=STATUS_CHOICES, default='proposed')
    proposed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='proposed_escrows')
    completed_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # FR-25: both parties must digitally agree to the PDF project agreement
    # before the poster may pay. "developer_agreed" now means the developer/
    # team lead consented to the terms — not that they owe a deposit.
    poster_agreed = models.BooleanField(default=False)
    developer_agreed = models.BooleanField(default=False)
    poster_agreed_at = models.DateTimeField(blank=True, null=True)
    developer_agreed_at = models.DateTimeField(blank=True, null=True)

    # FR-28: platform escrow management fee (2-5%), captured at proposal time
    # so later changes to the site-wide default don't retroactively change it.
    platform_fee_percent = models.DecimalField(max_digits=4, decimal_places=2, default=0)

    # FR-26/27/43: forfeiture/refund bookkeeping for whoever quit. Since only
    # the poster funds escrow, "developer forfeits" now means their unreleased
    # milestone earnings are refunded to the poster; "poster forfeits" means
    # the remaining unreleased balance is paid out to the developer.
    forfeited_party = models.CharField(
        max_length=20, blank=True, null=True,
        choices=(('poster', 'Poster'), ('developer', 'Developer')),
    )
    forfeit_reason = models.TextField(blank=True, null=True)

    def save(self, *args, **kwargs):
        if not self.platform_fee_percent:
            import decimal
            # ESCROW_PLATFORM_FEE_PERCENT is a plain float from settings/env —
            # convert via str() to avoid binary-float imprecision leaking into
            # a DecimalField (item 4 requires Decimal throughout).
            self.platform_fee_percent = decimal.Decimal(str(settings.ESCROW_PLATFORM_FEE_PERCENT))
        super().save(*args, **kwargs)

    @property
    def amount_funded(self):
        """Always summed live from EscrowTransaction rows — never a hand-
        maintained counter, so it can never drift from the ledger that's
        actually the source of truth."""
        total = self.transactions.filter(
            type__in=['deposit', 'topup'], status='success'
        ).aggregate(total=Sum('amount'))['total']
        return total or decimal.Decimal('0.00')

    @property
    def amount_released(self):
        """Everything that's left escrow (milestone releases, forfeiture
        payouts, and refunds) — summed live from the transaction ledger for
        the same reason as amount_funded above."""
        total = self.transactions.filter(
            type__in=['release', 'forfeit', 'refund'], status='success'
        ).aggregate(total=Sum('amount'))['total']
        return total or decimal.Decimal('0.00')

    def remaining_available(self):
        """Deposited but not yet released — the ceiling for any single release."""
        return self.amount_funded - self.amount_released

    def full_deposit_amount(self):
        """The amount due for the *initial* deposit (70% or 100% of agreed_cost)."""
        import decimal
        return (decimal.Decimal(str(self.agreed_cost)) * decimal.Decimal(str(self.funding_percent_choice)) / decimal.Decimal('100')).quantize(
            decimal.Decimal('0.01'), rounding=decimal.ROUND_HALF_UP
        )

    def topup_amount(self):
        """What's left to reach 100% funding (0 if already fully funded)."""
        import decimal
        full = decimal.Decimal(str(self.agreed_cost)).quantize(decimal.Decimal('0.01'), rounding=decimal.ROUND_HALF_UP)
        remaining = full - self.amount_funded
        return remaining if remaining > 0 else decimal.Decimal('0.00')

    def fee_amount(self, amount):
        import decimal
        return (decimal.Decimal(str(amount)) * (self.platform_fee_percent / decimal.Decimal('100'))).quantize(
            decimal.Decimal('0.01'), rounding=decimal.ROUND_HALF_UP
        )

    def net_payout(self, amount):
        import decimal
        return decimal.Decimal(str(amount)) - self.fee_amount(amount)

    def __str__(self):
        return f"Escrow for {self.problem.title} - {self.status} ({self.agreed_cost} GHS)"


class EscrowTransaction(models.Model):
    """Item 4's audit trail: every deposit, top-up, release, forfeit, and
    refund is a row here — this table is the source of truth; Escrow's
    amount_funded/amount_released properties are always summed live from it."""
    TYPE_CHOICES = (
        ('deposit', 'Initial Deposit'),
        ('topup', 'Top-Up Deposit'),
        ('release', 'Milestone Release'),
        ('forfeit', 'Forfeiture Payout'),
        ('refund', 'Refund'),
    )
    STATUS_CHOICES = (
        ('pending', 'Pending'),
        ('success', 'Success'),
        ('failed', 'Failed'),
    )

    escrow = models.ForeignKey(Escrow, on_delete=models.CASCADE, related_name='transactions')
    milestone = models.ForeignKey('Milestone', on_delete=models.SET_NULL, null=True, blank=True, related_name='escrow_transactions')
    type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    paystack_reference = models.CharField(max_length=100, blank=True, null=True, unique=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='success')
    notes = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f"{self.get_type_display()} — {self.amount} GHS ({self.escrow.problem.title})"


class Milestone(models.Model):
    """Item 3/4: a weighted checkpoint on a project. Submitting one requires
    a GitHub repo link on the Problem; confirming one (poster/admin) triggers
    both the GitHub fork-sync (item 3) and the proportional escrow release
    (item 4). The sole progress-tracking mechanism in the app — the legacy
    free-form ProgressUpdate log was removed in favor of this."""

    STATUS_CHOICES = (
        ('pending', 'Pending'),
        ('submitted', 'Submitted for Review'),
        ('confirmed', 'Confirmed'),
        ('awaiting_topup', 'Awaiting Remaining Balance'),
        ('awaiting_payout_details', "Awaiting Developer's Payout Details"),
        ('transfer_failed', 'Payout Failed — Needs Retry'),
        ('rejected', 'Rejected'),
    )
    GITHUB_SYNC_STATUS_CHOICES = (
        ('not_synced', 'Not Synced'),
        ('pending', 'Pending'),
        ('synced', 'Synced'),
        ('failed', 'Failed'),
    )

    problem = models.ForeignKey(Problem, on_delete=models.CASCADE, related_name='milestones')
    title = models.CharField(max_length=255)
    order = models.PositiveIntegerField(default=0)
    percentage_weight = models.DecimalField(max_digits=5, decimal_places=2)
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='pending')

    note = models.TextField(blank=True, null=True)
    attachment = models.FileField(upload_to='milestone_attachments/', blank=True, null=True)
    submitted_at = models.DateTimeField(blank=True, null=True)
    confirmed_at = models.DateTimeField(blank=True, null=True)
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='confirmed_milestones',
    )
    rejection_reason = models.TextField(blank=True, null=True)

    # Who created this milestone entry — an admin (via Manage Problems) or
    # the developer themselves (self-proposed, still payment-gated by
    # poster/admin confirmation). Null for the system-auto-created 0%-weight
    # kickoff milestone.
    proposed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='proposed_milestones',
    )

    # Item 3: GitHub sync bookkeeping, populated by the Celery task triggered
    # on confirmation.
    github_sync_status = models.CharField(max_length=20, choices=GITHUB_SYNC_STATUS_CHOICES, default='not_synced')
    github_fork_url = models.CharField(max_length=500, blank=True, null=True)
    github_synced_at = models.DateTimeField(blank=True, null=True)
    github_sync_error = models.TextField(blank=True, null=True)

    class Meta:
        ordering = ['order', 'id']

    def __str__(self):
        return f"{self.problem.title} — {self.title} ({self.percentage_weight}%) [{self.status}]"

