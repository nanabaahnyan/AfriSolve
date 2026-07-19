from django.conf import settings
from django.core.mail import send_mail

from .models import Notification


def notify(user, message, subject="AfriSolve Hub Notification"):
    """Create an in-app notification (FR-39) and, when the recipient has
    opted in, mirror it by email (FR-40)."""
    Notification.objects.create(user=user, message=message)

    if user.email and getattr(user, "email_notifications", True):
        send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=True,
        )
