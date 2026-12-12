from django.core.management.base import BaseCommand

from payments.services import payments_enabled, sync_open_payments


class Command(BaseCommand):
    help = (
        'Check open booking payments with MakyPay and make their appointments, so bookings '
        'go through even when the patient has closed the page. Run every minute '
        '(Windows Task Scheduler or cron). Safe to run repeatedly.'
    )

    def handle(self, *args, **options):
        if not payments_enabled():
            self.stdout.write('Booking payments are switched off (no MakyPay keys). Nothing to do.')
            return
        results = sync_open_payments()
        if not results:
            self.stdout.write('No open payments.')
            return
        summary = ', '.join(f'{count} {status}' for status, count in sorted(results.items()))
        self.stdout.write(self.style.SUCCESS(f'Checked payments: {summary}.'))
