"""
Demo data for development: verified professionals with services and open
slots, so the patient Find Professionals page can be seen with many results.

    python manage.py seed_demo_professionals            # 24 professionals
    python manage.py seed_demo_professionals --count 40
    python manage.py seed_demo_professionals --clear    # remove all demo data

Every demo account has an @easydoctor.test email and an unusable password
(nobody can sign in as one). Never run this against the production database.
"""

import random
from datetime import time, timedelta

from django.contrib.auth.models import Permission
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import User
from availability.models import AvailabilitySlot, kampala_now
from professionals.models import ProfessionalProfile
from services.models import HomeCareService, ProfessionalService
from verification.models import OFFICIAL_PORTAL_URL, VerificationStatus

DEMO_DOMAIN = 'easydoctor.test'
REVIEWER_EMAIL = f'demo.reviewer@{DEMO_DOMAIN}'

Title = ProfessionalProfile.ProfessionalTitle
Council = ProfessionalProfile.ProfessionalCouncil
Practice = ProfessionalProfile.PracticeType

FIRST_NAMES = [
    'Grace', 'Joseph', 'Sarah', 'Brian', 'Esther', 'Daniel', 'Ruth', 'Patrick', 'Agnes', 'Moses',
    'Florence', 'Samuel', 'Harriet', 'Isaac', 'Juliet', 'Ronald', 'Prossy', 'Emmanuel', 'Doreen',
    'Andrew', 'Winnie', 'Peter', 'Sylvia', 'Henry',
]
LAST_NAMES = [
    'Nakato', 'Okello', 'Namusoke', 'Mugisha', 'Achieng', 'Ssemwogerere', 'Atim', 'Byaruhanga',
    'Nabirye', 'Opio', 'Kyomuhendo', 'Wasswa', 'Nalubega', 'Tumusiime', 'Akello', 'Lubega',
    'Nansubuga', 'Ochieng', 'Birungi', 'Kato', 'Nampijja', 'Odongo', 'Asiimwe', 'Mukasa',
]
DISTRICTS = ['Kampala', 'Wakiso', 'Mukono', 'Entebbe', 'Jinja', 'Mbarara', 'Gulu', 'Masaka']
# (title, council, qualifications)
PROFILES = [
    (Title.NURSE, Council.UNMC, ['Diploma in Nursing', 'BSc Nursing', 'Certificate in Nursing']),
    (Title.MIDWIFE, Council.UNMC, ['Diploma in Midwifery', 'BSc Midwifery']),
    (Title.DOCTOR, Council.UMDPC, ['MBChB', 'MBChB, MMed Internal Medicine', 'MBChB, MMed Paediatrics']),
    (Title.CLINICAL_OFFICER, Council.AHPC, ['Diploma in Clinical Medicine']),
    (Title.PHARMACIST, Council.PSU, ['Bachelor of Pharmacy']),
    (Title.ALLIED_HEALTH, Council.AHPC, ['Diploma in Physiotherapy', 'BSc Physiotherapy']),
]
SLOT_TIMES = [(time(8), time(10)), (time(9), time(11)), (time(11), time(13)), (time(14), time(16)), (time(16), time(18))]


def demo_users():
    return User.objects.filter(email__iendswith=f'@{DEMO_DOMAIN}')


class Command(BaseCommand):
    help = 'Create demo verified professionals for development (see the module docstring).'

    def add_arguments(self, parser):
        parser.add_argument('--count', type=int, default=24, help='How many professionals to create (default 24).')
        parser.add_argument('--clear', action='store_true', help='Delete every demo account and stop.')

    def handle(self, *args, count, clear, **options):
        if clear:
            with transaction.atomic():
                professionals = ProfessionalProfile.objects.filter(user__in=demo_users())
                AvailabilitySlot.objects.filter(professional__in=professionals, appointments__isnull=True).delete()
                deleted, _ = demo_users().delete()
            self.stdout.write(self.style.SUCCESS(f'Demo data removed ({deleted} records).'))
            return

        services = list(HomeCareService.objects.filter(is_active=True))
        if not services:
            raise CommandError('No services yet: run "python manage.py seed_home_care_services" first.')

        rng = random.Random(2026)
        start = ProfessionalProfile.objects.filter(user__in=demo_users()).count()
        with transaction.atomic():
            reviewer = self._reviewer()
            for n in range(start, start + count):
                self._professional(n, rng, services, reviewer)
        self.stdout.write(self.style.SUCCESS(
            f'{count} demo professionals created. Remove them with --clear.'
        ))

    def _reviewer(self):
        reviewer, created = User.objects.get_or_create(
            email=REVIEWER_EMAIL,
            defaults={'first_name': 'Demo', 'last_name': 'Reviewer', 'role': User.Role.ADMINISTRATOR, 'is_staff': True},
        )
        if created:
            reviewer.set_unusable_password()
            reviewer.save()
            reviewer.user_permissions.add(Permission.objects.get(codename='review_professionalverification'))
        return User.objects.get(pk=reviewer.pk)  # fresh permission cache

    def _professional(self, n, rng, services, reviewer):
        title, council, qualifications = PROFILES[n % len(PROFILES)]
        first, last = FIRST_NAMES[n % len(FIRST_NAMES)], LAST_NAMES[(n * 7) % len(LAST_NAMES)]
        user = User.objects.create_user(
            f'demo.pro{n}@{DEMO_DOMAIN}', None, first_name=first, last_name=last,
            role=User.Role.HEALTHCARE_PROFESSIONAL, phone_number=f'+2567000{n:05d}',
        )
        years = rng.randint(2, 25)
        profile = ProfessionalProfile.objects.create(
            user=user, professional_title=title, registration_number=f'DEMO/{n:04d}',
            professional_council=council, qualification=rng.choice(qualifications),
            years_of_experience=years, district=rng.choice(DISTRICTS),
            practice_type=Practice.INDEPENDENT if n % 3 else Practice.HOSPITAL_AFFILIATED,
            bio=f'{years} years of home care experience. Demo profile.',
        )
        for service in rng.sample(services, k=min(len(services), rng.randint(2, 4))):
            ProfessionalService.objects.create(professional=profile, service=service)
        record = profile.verification_records.get(status=VerificationStatus.PENDING)
        record.record_decision(
            status=VerificationStatus.VERIFIED, checked_by=reviewer,
            source_reference=f'{OFFICIAL_PORTAL_URL} - demo data', notes='Demo data, not a real check.',
        )
        today = kampala_now().date()
        for day in rng.sample(range(1, 15), k=rng.randint(0, 4)):  # some have no open slots
            start_time, end_time = rng.choice(SLOT_TIMES)
            AvailabilitySlot.objects.get_or_create(
                professional=profile, date=today + timedelta(days=day),
                start_time=start_time, defaults={'end_time': end_time},
            )
