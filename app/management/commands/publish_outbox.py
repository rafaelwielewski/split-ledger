from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from app.services.outbox import publish_next, webhook_sender


class Command(BaseCommand):
    help = 'Send every due outbox event to WEBHOOK_URL and exit. Run it from cron; running several is safe.'

    def handle(self, *args, **options):
        if not settings.WEBHOOK_URL.startswith(('http://', 'https://')) or not settings.WEBHOOK_SECRET:
            raise CommandError('Set WEBHOOK_URL (http or https) and WEBHOOK_SECRET.')

        send = webhook_sender(settings.WEBHOOK_URL, settings.WEBHOOK_SECRET)
        started_at = timezone.now()  # fixed, so an event that fails now waits for the next run
        delivered = failed = 0
        while (result := publish_next(send, due_by=started_at)) is not None:
            delivered += result
            failed += not result
        self.stdout.write(f'{delivered} delivered, {failed} to retry')
