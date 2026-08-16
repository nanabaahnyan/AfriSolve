from email.utils import parseaddr

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

from .models import Notification


def notify(user, message, subject="AfriSolve Hub Notification", send_email=True):
    """Create an in-app notification (FR-39) and, when the recipient has
    opted in, mirror it by a professional branded email (FR-40) — subject,
    greeting, body, sign-off, and a footer with AfriSolve's contact email.
    No icons/emoji in either channel; the message text itself must stay
    clean for that to hold.

    send_email=False keeps this in-app only — used for high-frequency events
    like chat messages, where an email per message would be spammy."""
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
        email.send(fail_silently=True)
