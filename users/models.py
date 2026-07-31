from django.db import models
from django.contrib.auth.models import AbstractUser

class CustomUser(AbstractUser):
    ROLE_CHOICES = (
        ('poster', 'Problem Poster'),
        ('developer', 'Developer'),
        ('admin', 'Administrator'),
    )
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='poster')

    # Admin soft-delete (item 1). Distinct from `is_active`, which already
    # means "user deactivated their own account" — conflating the two would
    # let a self-deactivation look like an admin deletion and vice versa.
    is_deleted = models.BooleanField(default=False)

    profile_image = models.ImageField(upload_to='profile_images/', blank=True, null=True)

    # Item 6: email verification replaces Ghana Card KYC. No grandfathering —
    # every user (including those previously Ghana-Card-verified) starts
    # unverified and must confirm their email via the signed link.
    is_verified = models.BooleanField(default=False)
    verified_at = models.DateTimeField(blank=True, null=True)

    # User Preferences
    email_notifications = models.BooleanField(default=True)
    browser_notifications = models.BooleanField(default=True)
    marketing_notifications = models.BooleanField(default=False)
    update_notifications = models.BooleanField(default=True)

    public_profile = models.BooleanField(default=True)
    show_email = models.BooleanField(default=False)

    # Social Links
    github_url = models.URLField(max_length=255, blank=True, null=True)
    linkedin_url = models.URLField(max_length=255, blank=True, null=True)

    # Dashboard onboarding tour (developer/poster only) — set once the user
    # finishes or skips it, so it never shows again for that account.
    has_seen_dashboard_tour = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.username} ({self.get_role_display()})"
