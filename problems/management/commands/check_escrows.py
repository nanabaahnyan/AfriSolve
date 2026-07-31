from django.core.management.base import BaseCommand
from django.utils import timezone
from datetime import timedelta
from django.db import transaction
from problems.models import Escrow, Message
from problems.escrow_engine import auto_release_remaining
from notifications.utils import notify
import logging

logger = logging.getLogger(__name__)

class Command(BaseCommand):
    help = 'Scans funded escrows past the 7-day review period and auto-releases the remaining balance.'

    def handle(self, *args, **options):
        now = timezone.now()
        review_threshold = now - timedelta(days=7)

        expired_escrows = Escrow.objects.filter(
            status='funded',
            completed_at__lte=review_threshold
        )

        if not expired_escrows.exists():
            self.stdout.write(self.style.SUCCESS("No expired escrows found. Everything is up to date."))
            return

        self.stdout.write(f"Found {expired_escrows.count()} expired escrows. Starting auto-release process...")

        for escrow in expired_escrows:
            try:
                with transaction.atomic():
                    problem = escrow.problem
                    remaining = escrow.remaining_available()

                    ok, message = auto_release_remaining(escrow)
                    if not ok:
                        raise Exception(message)

                    Message.objects.create(
                        problem=problem,
                        sender=problem.poster,
                        content=f"SYSTEM: The 7-day review period has expired without action. The remaining escrow balance ({remaining} GHS) has been automatically released to the developer."
                    )

                    if problem.assigned_developer:
                        notify(
                            user=problem.assigned_developer,
                            message=f"System Alert: The 7-day review clock for '{problem.title}' has expired. Your remaining escrow balance ({remaining} GHS) has been auto-released."
                        )
                    notify(
                        user=problem.poster,
                        message=f"System Alert: Escrow for '{problem.title}' was automatically released to the developer as the 7-day review period expired."
                    )

                    self.stdout.write(self.style.SUCCESS(f"Successfully auto-released escrow ID {escrow.id} for project '{problem.title}'"))

            except Exception as e:
                logger.error(f"Error auto-releasing escrow ID {escrow.id}: {e}")
                self.stdout.write(self.style.ERROR(f"Failed to auto-release escrow ID {escrow.id}: {str(e)}"))

        self.stdout.write(self.style.SUCCESS("Auto-release cycle completed."))
