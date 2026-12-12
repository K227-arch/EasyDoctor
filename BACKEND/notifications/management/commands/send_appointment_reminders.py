from datetime import timedelta

from django.core.management.base import BaseCommand

from notifications.events import send_appointment_reminders


class Command(BaseCommand):
    help = (
        'Notify patients and professionals of accepted appointments starting soon. '
        'Safe to run repeatedly (e.g. hourly with Windows Task Scheduler or cron): '
        'nobody is reminded twice for the same appointment and lead time.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--hours', type=int, default=24,
            help='Remind about appointments starting within this many hours (default 24).',
        )

    def handle(self, *args, **options):
        count = send_appointment_reminders(lead=timedelta(hours=options['hours']))
        self.stdout.write(self.style.SUCCESS(f'{count} reminder notification(s) created.'))
