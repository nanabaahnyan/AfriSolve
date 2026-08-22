import decimal

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator, FileExtensionValidator
from django.db import models
from django.db.models import Sum
from django.conf import settings

GITHUB_REPO_URL_VALIDATOR = RegexValidator(
    regex=r'^https://github\.com/[\w.\-]+/[\w.\-]+/?$',
    message="Enter a valid GitHub repository URL, e.g. https://github.com/owner/repo",
)

ATTACHMENT_EXTENSION_VALIDATOR = FileExtensionValidator(
    allowed_extensions=['jpg', 'jpeg', 'png', 'gif', 'webp', 'pdf', 'doc', 'docx', 'xls', 'xlsx', 'txt', 'zip'],
)
ATTACHMENT_MAX_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB


# Only enforced automatically by a ModelForm's full_clean(); views that build these objects via
# .objects.create() directly (bypassing a form) must call this explicitly before saving.
def validate_attachment_size(f):
    if f.size > ATTACHMENT_MAX_SIZE_BYTES:
        raise ValidationError(f"File too large — maximum size is {ATTACHMENT_MAX_SIZE_BYTES // (1024 * 1024)} MB.")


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

    # Completed reads 100% regardless of weights; otherwise the live sum of confirmed Milestone weights — the sole progress-tracking source.
    @property
    def current_progress(self):
        if self.status == 'completed':
            return 100

        confirmed_weight = self.milestones.filter(status='confirmed').aggregate(
            total=Sum('percentage_weight')
        )['total'] or 0
        return int(round(confirmed_weight))


# Files attached to a problem at posting time (FR-09).
class ProblemAttachment(models.Model):
    problem = models.ForeignKey(Problem, on_delete=models.CASCADE, related_name='attachments')
    file = models.FileField(upload_to='problem_attachments/', validators=[ATTACHMENT_EXTENSION_VALIDATOR, validate_attachment_size])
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


# Poster-given feedback on an individual developer's work on one project. One row per
# (problem, developer) — for a team project, the poster rates each team member
# separately, not just the team as a whole. Editable by the poster (re-submitting
# updates the existing row rather than creating a duplicate).
class DeveloperRating(models.Model):
    problem = models.ForeignKey(Problem, on_delete=models.CASCADE, related_name='ratings')
    poster = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='ratings_given')
    developer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='ratings_received')
    score = models.PositiveSmallIntegerField()
    comment = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('problem', 'developer')
        ordering = ['-updated_at']

    def clean(self):
        if not (1 <= self.score <= 5):
            raise ValidationError("Rating score must be between 1 and 5.")

    def __str__(self):
        return f"{self.developer.username} rated {self.score}/5 on '{self.problem.title}'"


# Project-scoped chat between poster and the assigned developer/team.
class Message(models.Model):
    problem = models.ForeignKey(Problem, on_delete=models.CASCADE, related_name='messages')
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='sent_messages')
    content = models.TextField(blank=True)
    attachment = models.FileField(upload_to='chat_attachments/', blank=True, null=True, validators=[ATTACHMENT_EXTENSION_VALIDATOR, validate_attachment_size])
    reply_to = models.ForeignKey('self', null=True, blank=True, on_delete=models.SET_NULL, related_name='replies')
    created_at = models.DateTimeField(auto_now_add=True)
    is_read = models.BooleanField(default=False)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f"{self.sender.username} → {self.problem.title}: {self.content[:40]}"


# Item 4: replaces the old 20%/20% EscrowAgreement — poster funds 70/100% upfront, developer pays nothing; released progressively per Milestone, never more than funded.
class Escrow(models.Model):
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

    # FR-25: both parties must digitally agree to the PDF agreement before paying; developer_agreed means consent to terms, not a deposit owed.
    poster_agreed = models.BooleanField(default=False)
    developer_agreed = models.BooleanField(default=False)
    poster_agreed_at = models.DateTimeField(blank=True, null=True)
    developer_agreed_at = models.DateTimeField(blank=True, null=True)

    # FR-28: platform fee (2-5%) captured at proposal time so later site-wide default changes don't apply retroactively.
    platform_fee_percent = models.DecimalField(max_digits=4, decimal_places=2, default=0)

    # FR-26/27/43: forfeiture bookkeeping — developer forfeits refunds unreleased earnings to the poster; poster forfeits pays the remaining balance to the developer.
    forfeited_party = models.CharField(
        max_length=20, blank=True, null=True,
        choices=(('poster', 'Poster'), ('developer', 'Developer')),
    )
    forfeit_reason = models.TextField(blank=True, null=True)

    def save(self, *args, **kwargs):
        if not self.platform_fee_percent:
            import decimal
            # ESCROW_PLATFORM_FEE_PERCENT is a plain float — convert via str() to avoid binary-float imprecision leaking into a DecimalField.
            self.platform_fee_percent = decimal.Decimal(str(settings.ESCROW_PLATFORM_FEE_PERCENT))
        super().save(*args, **kwargs)

    # Always summed live from EscrowTransaction rows — never a hand-maintained counter that could drift from the ledger.
    @property
    def amount_funded(self):
        total = self.transactions.filter(
            type__in=['deposit', 'topup'], status='success'
        ).aggregate(total=Sum('amount'))['total']
        return total or decimal.Decimal('0.00')

    # Everything that's left escrow (releases, forfeitures, refunds) — summed live from the ledger, same reason as amount_funded.
    @property
    def amount_released(self):
        total = self.transactions.filter(
            type__in=['release', 'forfeit', 'refund'], status='success'
        ).aggregate(total=Sum('amount'))['total']
        return total or decimal.Decimal('0.00')

    # Deposited but not yet released — the ceiling for any single release.
    def remaining_available(self):
        return self.amount_funded - self.amount_released

    # The amount due for the initial deposit (70% or 100% of agreed_cost).
    def full_deposit_amount(self):
        import decimal
        return (decimal.Decimal(str(self.agreed_cost)) * decimal.Decimal(str(self.funding_percent_choice)) / decimal.Decimal('100')).quantize(
            decimal.Decimal('0.01'), rounding=decimal.ROUND_HALF_UP
        )

    # What's left to reach 100% funding (0 if already fully funded).
    def topup_amount(self):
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


# Item 4's audit trail — every deposit/topup/release/forfeit/refund is a row here; this table is the source of truth.
class EscrowTransaction(models.Model):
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


# Item 3/4: weighted project checkpoint — submit requires a GitHub repo link, confirm triggers fork-sync + proportional escrow release. Replaces the old ProgressUpdate log.
class Milestone(models.Model):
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
    attachment = models.FileField(upload_to='milestone_attachments/', blank=True, null=True, validators=[ATTACHMENT_EXTENSION_VALIDATOR, validate_attachment_size])
    submitted_at = models.DateTimeField(blank=True, null=True)
    confirmed_at = models.DateTimeField(blank=True, null=True)
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='confirmed_milestones',
    )
    rejection_reason = models.TextField(blank=True, null=True)

    # Who created this milestone — admin or self-proposed developer (still payment-gated by confirmation); null for the auto-created 0% kickoff.
    proposed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='proposed_milestones',
    )

    # Item 3: GitHub sync bookkeeping, populated by the Celery task triggered on confirmation.
    github_sync_status = models.CharField(max_length=20, choices=GITHUB_SYNC_STATUS_CHOICES, default='not_synced')
    github_fork_url = models.CharField(max_length=500, blank=True, null=True)
    github_synced_at = models.DateTimeField(blank=True, null=True)
    github_sync_error = models.TextField(blank=True, null=True)

    class Meta:
        ordering = ['order', 'id']

    def __str__(self):
        return f"{self.problem.title} — {self.title} ({self.percentage_weight}%) [{self.status}]"

