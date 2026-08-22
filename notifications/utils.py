import logging
from email.utils import parseaddr

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

from .models import Notification

logger = logging.getLogger(__name__)


# Creates an in-app notification and mirrors it by email unless send_email=False (used for high-frequency events like chat messages, to avoid spamming).
def notify(user, message, subject="AfriSolve Hub Notification", send_email=True):
    Notification.objects.create(user=user, message=message)

    if send_email and user.email and getattr(user, "email_notifications", True):
        recipient_name = user.first_name or user.username
        contact_email = parseaddr(settings.DEFAULT_FROM_EMAIL)[1]

        plain_message = (
            f"Hi {recipient_name},\n\n"
            f"{message}\n\n"
            f"Sign in to AfriSolve Hub any time to view the full details.\n\n"
            f"Regards,\nThe AfriSolve Hub Team\n\n"
            f"---\n"
            f"This is an automated notification from AfriSolve Hub. Questions or concerns? "
            f"Reach us at {contact_email}.\n"
            f"You're receiving this because you have email notifications enabled on your "
            f"AfriSolve Hub account. You can manage this anytime in Settings."
        )
        html_message = render_to_string("emails/notification.html", {
            "recipient_name": recipient_name,
            "message": message,
            "contact_email": contact_email,
            "subject": subject,
        })

        email = EmailMultiAlternatives(
            subject=subject,
            body=plain_message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[user.email],
        )
        email.attach_alternative(html_message, "text/html")
        try:
            email.send(fail_silently=False)
        except Exception:
            # Log rather than fail_silently, so the in-app notification still lands but a dead mail server is visible.
            logger.exception("Failed to send notification email to %s", user.email)
