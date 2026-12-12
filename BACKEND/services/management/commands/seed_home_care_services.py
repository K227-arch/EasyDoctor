from django.core.management.base import BaseCommand
from django.db import transaction

from services.catalogue import seed_catalogue
from services.models import HomeCareService, ServiceCategory


class Command(BaseCommand):
    help = (
        'Create any missing categories and services of the predefined home healthcare '
        'catalogue. Safe to run repeatedly: existing records are never duplicated or changed.'
    )

    def handle(self, *args, **options):
        with transaction.atomic():
            categories, services = seed_catalogue(ServiceCategory, HomeCareService)
        self.stdout.write(self.style.SUCCESS(
            f'{categories} categor{"y" if categories == 1 else "ies"} and '
            f'{services} service(s) created.'
        ))
