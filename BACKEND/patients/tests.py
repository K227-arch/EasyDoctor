from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.utils import timezone

from .models import PatientProfile

User = get_user_model()

# These users exist only in the temporary test database.


def make_user(email, role=User.Role.PATIENT, **extra):
    return User.objects.create_user(
        email, 'S3cure-pass!', first_name='Test', last_name='User', role=role, **extra
    )


class PatientProfileModelTests(TestCase):
    def setUp(self):
        self.patient = make_user('patient@example.com')

    def test_create_profile_for_patient_user(self):
        profile = PatientProfile.objects.create(
            user=self.patient,
            date_of_birth=date(1995, 6, 15),
            gender=PatientProfile.Gender.FEMALE,
            district='Kampala',
            address='Plot 12, Kira Road',
        )
        profile.refresh_from_db()
        self.assertEqual(profile.user, self.patient)
        self.assertIsNotNone(profile.created_at)
        self.assertIsNotNone(profile.updated_at)

    def test_reverse_relation_from_user(self):
        profile = PatientProfile.objects.create(user=self.patient, district='Gulu')
        self.assertEqual(User.objects.get(pk=self.patient.pk).patient_profile, profile)

    def test_optional_fields_can_be_empty(self):
        profile = PatientProfile.objects.create(user=self.patient, district='Mbarara')
        self.assertIsNone(profile.date_of_birth)
        self.assertEqual(profile.gender, '')
        self.assertEqual(profile.address, '')

    def test_user_cannot_have_two_profiles(self):
        PatientProfile.objects.create(user=self.patient, district='Kampala')
        with self.assertRaises(ValidationError):
            PatientProfile.objects.create(user=self.patient, district='Wakiso')
        self.assertEqual(PatientProfile.objects.filter(user=self.patient).count(), 1)

    def test_database_enforces_one_profile_per_user(self):
        # bulk_create skips model validation, so this reaches PostgreSQL's
        # unique constraint directly.
        PatientProfile.objects.create(user=self.patient, district='Kampala')
        with self.assertRaises(IntegrityError), transaction.atomic():
            PatientProfile.objects.bulk_create([PatientProfile(user=self.patient, district='Wakiso')])

    def test_profile_requires_existing_user(self):
        with self.assertRaises(ValidationError):
            PatientProfile.objects.create(user_id=999999, district='Kampala')
        with self.assertRaises(ValidationError):
            PatientProfile.objects.create(district='Kampala')

    def test_database_rejects_missing_user(self):
        # Django's PostgreSQL foreign keys are checked at commit time, which
        # never happens inside a test, so force the check explicitly.
        with self.assertRaises(IntegrityError), transaction.atomic():
            PatientProfile.objects.bulk_create([PatientProfile(user_id=999999, district='Kampala')])
            connection.check_constraints()

    def test_only_patient_role_allowed(self):
        for role in (User.Role.HEALTHCARE_PROFESSIONAL, User.Role.ADMINISTRATOR):
            user = make_user(f'{role}@example.com', role=role)
            with self.assertRaises(ValidationError) as ctx:
                PatientProfile.objects.create(user=user, district='Kampala')
            self.assertIn('user', ctx.exception.message_dict)

    def test_district_required(self):
        for district in ('', '   '):
            with self.assertRaises(ValidationError) as ctx:
                PatientProfile.objects.create(user=self.patient, district=district)
            self.assertIn('district', ctx.exception.message_dict)

    def test_district_is_trimmed(self):
        profile = PatientProfile.objects.create(user=self.patient, district='  Jinja ')
        self.assertEqual(profile.district, 'Jinja')

    def test_invalid_gender_rejected(self):
        with self.assertRaises(ValidationError):
            PatientProfile.objects.create(user=self.patient, district='Kampala', gender='unknown')

    def test_date_of_birth_validation(self):
        tomorrow = timezone.localdate() + timedelta(days=1)
        for bad in (tomorrow, date(1800, 1, 1)):
            with self.assertRaises(ValidationError):
                PatientProfile.objects.create(user=self.patient, district='Kampala', date_of_birth=bad)

    def test_deleting_user_deletes_profile(self):
        PatientProfile.objects.create(user=self.patient, district='Kampala')
        self.patient.delete()
        self.assertEqual(PatientProfile.objects.count(), 0)


class PatientProfileAdminTests(TestCase):
    def setUp(self):
        admin = User.objects.create_superuser(
            'admin@example.com', 'S3cure-pass!', first_name='Ad', last_name='Min'
        )
        self.client.force_login(admin)
        self.patient = make_user('jane@example.com')
        self.profile = PatientProfile.objects.create(
            user=self.patient, district='Kampala', gender=PatientProfile.Gender.FEMALE
        )

    def test_list_search_and_filters(self):
        base = '/admin/patients/patientprofile/'
        for query in ('', '?q=jane', '?q=Test+User', '?gender=female', '?district=Kampala'):
            response = self.client.get(base + query)
            self.assertEqual(response.status_code, 200, query)
            self.assertContains(response, 'jane@example.com')

    def test_change_page_links_to_user_account(self):
        response = self.client.get(f'/admin/patients/patientprofile/{self.profile.pk}/change/')
        self.assertContains(response, f'/admin/accounts/user/{self.patient.pk}/change/')

    def test_add_page_loads(self):
        self.assertEqual(self.client.get('/admin/patients/patientprofile/add/').status_code, 200)
