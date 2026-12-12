from django.core.management.base import BaseCommand

from verification.services import expire_lapsed_verifications


class Command(BaseCommand):
    help = (
        'Mark Verified records whose licence expiry date has passed as Expired, '
        'and open a new Pending check for each. Run daily (e.g. Windows Task Scheduler or cron).'
    )

    def handle(self, *args, **options):
        count = expire_lapsed_verifications()
        self.stdout.write(self.style.SUCCESS(f'{count} verification(s) marked as expired.'))
