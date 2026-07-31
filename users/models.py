import hashlib

from django.conf import settings
from django.db import models
from django.contrib.auth.models import AbstractUser

from .fields import EncryptedCharField

class CustomUser(AbstractUser):
    ROLE_CHOICES = (
        ('poster', 'Problem Poster'),
        ('developer', 'Developer'),
        ('admin', 'Administrator'),
    )
    VERIFICATION_STATUS_CHOICES = (
        ('pending', 'Pending Verification'),
        ('verified', 'Verified'),
        ('rejected', 'Rejected'),
    )
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='poster')

    # Admin soft-delete (item 1). Distinct from `is_active`, which already
    # means "user deactivated their own account" — conflating the two would
    # let a self-deactivation look like an admin deletion and vice versa.
    is_deleted = models.BooleanField(default=False)

    # Ghana Card number is encrypted at rest (FR-03/NFR-04). A separate
    # deterministic hash is kept for duplicate-number detection (FR-08) since
    # the encrypted value itself is non-deterministic and can't be indexed.
    ghana_card_number = EncryptedCharField(max_length=400, blank=True, null=True)
    ghana_card_number_hash = models.CharField(max_length=64, blank=True, null=True, unique=True, editable=False)
    ghana_card_front = models.ImageField(upload_to='private/id_pictures/front/', blank=True, null=True)
    ghana_card_back = models.ImageField(upload_to='private/id_pictures/back/', blank=True, null=True)
    profile_image = models.ImageField(upload_to='profile_images/', blank=True, null=True)

    # Admin-mediated Ghana Card verification (FR-04 through FR-07)
    verification_status = models.CharField(max_length=20, choices=VERIFICATION_STATUS_CHOICES, default='pending')
    verification_rejection_reason = models.TextField(blank=True, null=True)
    verified_at = models.DateTimeField(blank=True, null=True)
    verified_by = models.ForeignKey(
        'self', null=True, blank=True, on_delete=models.SET_NULL, related_name='verified_users'
    )
    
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

    @property
    def is_verified(self):
        return self.verification_status == 'verified'

    @staticmethod
    def hash_ghana_card_number(raw_number):
        normalized = raw_number.strip().upper()
        return hashlib.sha256((normalized + settings.SECRET_KEY).encode()).hexdigest()

    def save(self, *args, **kwargs):
        if self.ghana_card_number:
            self.ghana_card_number_hash = self.hash_ghana_card_number(self.ghana_card_number)
        else:
            self.ghana_card_number_hash = None
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.username} ({self.get_role_display()})"


class GhanaCardAccessLog(models.Model):
    """Audit trail of who viewed a user's unencrypted Ghana Card data (NFR-05)."""
    accessed_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='ghana_card_access_logs'
    )
    accessed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='ghana_card_accesses_made'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.accessed_by.username} viewed Ghana Card data of {self.accessed_user.username}"
