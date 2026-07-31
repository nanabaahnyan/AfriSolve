from django.core.validators import RegexValidator
from django.db import models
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
        latest = self.progress_updates.order_by('-created_at').first()
        return latest.percentage if latest else 0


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

class ProgressUpdate(models.Model):
    PROGRESS_CHOICES = (
        (0, '0% (Accepted)'),
        (30, '30% (Planning/Design)'),
        (50, '50% (Development)'),
        (80, '80% (Testing/Review)'),
        (100, '100% (Completed)'),
    )
    problem = models.ForeignKey(Problem, on_delete=models.CASCADE, related_name='progress_updates')
    developer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    percentage = models.IntegerField(choices=PROGRESS_CHOICES, default=0)
    note = models.TextField()
    attachment = models.FileField(upload_to='progress_attachments/', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.problem.title} - {self.percentage}%"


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


class EscrowAgreement(models.Model):
    STATUS_CHOICES = (
        ('proposed', 'Proposed'),
        ('agreed', 'Agreed & Unfunded'),
        ('partially_funded', 'Partially Funded'),
        ('fully_funded', 'Fully Funded / Active'),
        ('pending_release', 'Pending Admin Release'),
        ('completed', 'Completed & Released'),
        ('disputed', 'Disputed'),
        ('forfeited_by_developer', 'Forfeited by Developer'),
        ('forfeited_by_poster', 'Forfeited by Poster'),
        ('cancelled', 'Cancelled'),
    )

    problem = models.ForeignKey(Problem, on_delete=models.CASCADE, related_name='escrow_agreements')
    agreed_cost = models.DecimalField(max_digits=12, decimal_places=2)
    poster_deposit = models.DecimalField(max_digits=12, decimal_places=2)
    developer_deposit = models.DecimalField(max_digits=12, decimal_places=2)
    poster_paid = models.BooleanField(default=False)
    developer_paid = models.BooleanField(default=False)
    poster_tx_ref = models.CharField(max_length=100, blank=True, null=True, unique=True)
    developer_tx_ref = models.CharField(max_length=100, blank=True, null=True, unique=True)
    status = models.CharField(max_length=25, choices=STATUS_CHOICES, default='proposed')
    proposed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='proposed_escrows')
    completed_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # FR-25: both parties must digitally agree to the PDF project agreement
    # (cost, timeline, deliverables, forfeiture terms) before they may pay.
    poster_agreed = models.BooleanField(default=False)
    developer_agreed = models.BooleanField(default=False)
    poster_agreed_at = models.DateTimeField(blank=True, null=True)
    developer_agreed_at = models.DateTimeField(blank=True, null=True)

    # FR-28: platform escrow management fee (2-5%), captured at proposal time
    # so later changes to the site-wide default don't retroactively change it.
    platform_fee_percent = models.DecimalField(max_digits=4, decimal_places=2, default=0)

    # FR-26/27/43: forfeiture bookkeeping for the party who quit/abandoned.
    forfeited_party = models.CharField(
        max_length=20, blank=True, null=True,
        choices=(('poster', 'Poster'), ('developer', 'Developer')),
    )
    forfeit_reason = models.TextField(blank=True, null=True)
    forfeit_transfer_ref = models.CharField(max_length=100, blank=True, null=True)

    # FR-32/33: poster sign-off is a separate step from the admin-mediated
    # fund release — the poster flags delivery as accepted, then an admin
    # actually triggers the Paystack Transfer of the developer's payout.
    poster_signed_off_at = models.DateTimeField(blank=True, null=True)
    dev_payout_transfer_ref = models.CharField(max_length=100, blank=True, null=True)

    def save(self, *args, **kwargs):
        # Auto-calculate 20% deposits
        if self.agreed_cost:
            import decimal
            # Convert float/int to decimal safely
            agreed = decimal.Decimal(str(self.agreed_cost))
            self.poster_deposit = agreed * decimal.Decimal('0.20')
            self.developer_deposit = agreed * decimal.Decimal('0.20')
        if not self.platform_fee_percent:
            self.platform_fee_percent = settings.ESCROW_PLATFORM_FEE_PERCENT
        super().save(*args, **kwargs)

    def fee_amount(self, deposit_amount):
        import decimal
        return (decimal.Decimal(str(deposit_amount)) * (self.platform_fee_percent / decimal.Decimal('100'))).quantize(decimal.Decimal('0.01'))

    def net_payout(self, deposit_amount):
        import decimal
        return decimal.Decimal(str(deposit_amount)) - self.fee_amount(deposit_amount)

    def __str__(self):
        return f"Escrow for {self.problem.title} - {self.status} ({self.agreed_cost} GHS)"


class Milestone(models.Model):
    """Item 3/4: a weighted checkpoint on a project. Submitting one requires
    a GitHub repo link on the Problem; confirming one (poster/admin) triggers
    both the GitHub fork-sync (item 3) and, once item 4 lands, the
    proportional escrow release. Distinct from ProgressUpdate, which remains
    the developer's free-form percentage/notes log."""

    STATUS_CHOICES = (
        ('pending', 'Pending'),
        ('submitted', 'Submitted for Review'),
        ('confirmed', 'Confirmed'),
        ('awaiting_topup', 'Awaiting Remaining Balance'),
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
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')

    note = models.TextField(blank=True, null=True)
    attachment = models.FileField(upload_to='milestone_attachments/', blank=True, null=True)
    submitted_at = models.DateTimeField(blank=True, null=True)
    confirmed_at = models.DateTimeField(blank=True, null=True)
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='confirmed_milestones',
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

