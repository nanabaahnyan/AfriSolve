from datetime import timedelta

from django.db import models
from django.conf import settings
from django.utils import timezone


class Team(models.Model):
    STATUS_CHOICES = (
        ('forming', 'Forming'),
        ('active', 'Active'),
        ('failed', 'Failed'),
    )
    name = models.CharField(max_length=255, unique=True)
    leader = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='led_teams')
    description = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='forming')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} [{self.status}]"

    def accepted_invite_count(self):
        return self.invitations.filter(status='accepted').count()

    def active_member_count(self):
        return self.memberships.count()

    def has_pending_or_unresolved_invites(self):
        return self.invitations.filter(status='pending').exists()

    def save(self, *args, **kwargs):
        # Item 2: a team can never be persisted as 'active' with zero accepted
        # invitations — enforced here (not just in the view) so it can't be
        # bypassed via the API/shell/serializer manipulation.
        if self.status == 'active':
            accepted = self.invitations.filter(status='accepted').count() if self.pk else 0
            if accepted < 1:
                raise ValueError("A team cannot be set to 'active' with zero accepted invitations.")
        super().save(*args, **kwargs)


class TeamMembership(models.Model):
    ROLE_CHOICES = (
        ('Team Lead', 'Team Lead'),
        ('Member', 'Member'),
    )
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name='memberships')
    developer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='team_memberships')
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='Member')
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('team', 'developer')

    def __str__(self):
        return f"{self.developer.username} — {self.role} in {self.team.name}"


class TeamInvitation(models.Model):
    STATUS_CHOICES = (
        ('pending', 'Pending'),
        ('accepted', 'Accepted'),
        ('declined', 'Declined'),
        ('expired', 'Expired'),
    )
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name='invitations')
    invitee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='team_invitations')
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='sent_team_invitations',
        null=True, blank=True,
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    token = models.CharField(max_length=255, blank=True)
    invited_at = models.DateTimeField(auto_now_add=True)
    responded_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ('team', 'invitee')

    def save(self, *args, **kwargs):
        if not self.pk and not self.expires_at:
            self.expires_at = timezone.now() + timedelta(days=7)
        super().save(*args, **kwargs)

    def is_expired(self):
        return bool(self.expires_at) and timezone.now() > self.expires_at

    def __str__(self):
        return f"{self.invitee.username} invited to {self.team.name} [{self.status}]"
