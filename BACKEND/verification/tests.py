from datetime import date, timedelta
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from hospitals.models import Hospital, HospitalAffiliation
from professionals.models import ProfessionalProfile

from .models import OFFICIAL_PORTAL_URL, ProfessionalVerification, VerificationStatus
from .services import (
    expire_lapsed_verifications,
    get_current_verification,
    is_professional_verified,
    verified_professionals,
)

User = get_user_model()
Status = VerificationStatus
SOURCE = f'{OFFICIAL_PORTAL_URL} - searched by registration number'

# All records exist only in the temporary test database. Users have no
# password (hashing is slow); admin tests use force_login.


def make_user(email, **extra):
    extra.setdefault('first_name', 'Test')
    extra.setdefault('last_name', 'User')
    return User.objects.create_user(email, None, **extra)


def make_professional(email='doc@example.com', registration_number='UMDPC/1001', **extra):
    user = make_user(email, role=User.Role.HEALTHCARE_PROFESSIONAL, **extra)
    return ProfessionalProfile.objects.create(
        user=user,
        professional_title=ProfessionalProfile.ProfessionalTitle.DOCTOR,
        registration_number=registration_number,
        professional_council=ProfessionalProfile.ProfessionalCouncil.UMDPC,
        qualification='MBChB',
        years_of_experience=5,
        district='Kampala',
        practice_type=ProfessionalProfile.PracticeType.INDEPENDENT,
    )


def make_reviewer(email='reviewer@example.com'):
    """A staff administrator with the review permission (not a superuser)."""
    user = make_user(email, role=User.Role.ADMINISTRATOR, is_staff=True)
    user.user_permissions.add(Permission.objects.get(codename='review_professionalverification'))
    return User.objects.get(pk=user.pk)  # fresh permission cache


def pending_for(professional):
    return professional.verification_records.get(status=Status.PENDING)


class SubmissionTests(TestCase):
    """Submitting details opens a Pending check and never verifies anyone."""

    def test_new_profile_opens_pending_check(self):
        pro = make_professional()
        record = pending_for(pro)
        self.assertEqual(record.registration_number, 'UMDPC/1001')
        self.assertEqual(record.professional_council, 'umdpc')
        self.assertEqual(record.verification_method, ProfessionalVerification.Method.MANUAL_PORTAL_CHECK)
        self.assertIsNone(record.checked_by)
        self.assertFalse(is_professional_verified(pro))
        self.assertFalse(verified_professionals().exists())

    def test_editing_other_profile_fields_does_not_open_new_check(self):
        pro = make_professional()
        pro.bio = 'Updated bio'
        pro.save()
        self.assertEqual(pro.verification_records.count(), 1)

    def test_only_one_open_check_per_registration(self):
        pro = make_professional()
        with self.assertRaises(ValidationError):
            ProfessionalVerification.objects.create(professional=pro)

    def test_manual_record_copies_details_from_profile(self):
        pro = make_professional()
        reviewer = make_reviewer()
        pending_for(pro).record_decision(
            status=Status.REJECTED, checked_by=reviewer, source_reference=SOURCE, notes='Not found.'
        )
        record = ProfessionalVerification.objects.create(professional=pro)
        self.assertEqual(record.registration_number, 'UMDPC/1001')

    def test_new_record_needs_a_professional(self):
        with self.assertRaises(ValidationError):
            ProfessionalVerification.objects.create(registration_number='X/123', professional_council='umdpc')


class DecisionWorkflowTests(TestCase):
    def setUp(self):
        self.pro = make_professional()
        self.reviewer = make_reviewer()
        self.record = pending_for(self.pro)

    def test_approve_as_verified(self):
        self.record.record_decision(
            status=Status.VERIFIED, checked_by=self.reviewer, source_reference=SOURCE,
            licence_expiry_date=timezone.localdate() + timedelta(days=365),
        )
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, Status.VERIFIED)
        self.assertEqual(self.record.checked_by, self.reviewer)
        self.assertIsNotNone(self.record.checked_at)
        self.assertTrue(self.record.is_current)
        self.assertTrue(is_professional_verified(self.pro))
        self.assertEqual(get_current_verification(self.pro), self.record)
        self.assertEqual(list(verified_professionals()), [self.pro])

    def test_verified_requires_source(self):
        with self.assertRaises(ValidationError) as ctx:
            self.record.record_decision(status=Status.VERIFIED, checked_by=self.reviewer)
        self.assertIn('source_reference', ctx.exception.message_dict)
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, Status.PENDING)

    def test_reject_with_explanation(self):
        self.record.record_decision(
            status=Status.REJECTED, checked_by=self.reviewer, source_reference=SOURCE,
            notes='Registration number not found on the portal.',
        )
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, Status.REJECTED)
        self.assertFalse(self.record.is_current)
        self.assertFalse(is_professional_verified(self.pro))
        self.assertFalse(verified_professionals().exists())

    def test_reject_requires_explanation(self):
        with self.assertRaises(ValidationError) as ctx:
            self.record.record_decision(
                status=Status.REJECTED, checked_by=self.reviewer, source_reference=SOURCE
            )
        self.assertIn('verification_notes', ctx.exception.message_dict)

    def test_under_review_then_verified(self):
        self.record.record_decision(
            status=Status.UNDER_REVIEW, checked_by=self.reviewer, notes='Name differs; asked council.'
        )
        self.assertFalse(is_professional_verified(self.pro))
        self.record.record_decision(status=Status.VERIFIED, checked_by=self.reviewer, source_reference=SOURCE)
        self.assertTrue(is_professional_verified(self.pro))

    def test_superuser_can_decide(self):
        admin = User.objects.create_superuser('admin@example.com', None, first_name='A', last_name='B')
        self.record.record_decision(status=Status.VERIFIED, checked_by=admin, source_reference=SOURCE)
        self.assertTrue(is_professional_verified(self.pro))

    def test_cannot_start_as_expired(self):
        self.record.record_decision(
            status=Status.REJECTED, checked_by=self.reviewer, source_reference=SOURCE, notes='x'
        )
        with self.assertRaises(ValidationError):
            ProfessionalVerification.objects.create(professional=self.pro, status=Status.EXPIRED)


class AuthorisationTests(TestCase):
    """Only authorised administrators may record decisions."""

    def setUp(self):
        self.pro = make_professional()
        self.record = pending_for(self.pro)

    def _try(self, checker):
        with self.assertRaises(ValidationError) as ctx:
            self.record.record_decision(status=Status.VERIFIED, checked_by=checker, source_reference=SOURCE)
        self.assertIn('checked_by', ctx.exception.message_dict)
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, Status.PENDING)
        self.assertFalse(is_professional_verified(self.pro))

    def test_no_checker(self):
        self._try(None)

    def test_patient_cannot_verify(self):
        self._try(make_user('patient@example.com', role=User.Role.PATIENT))

    def test_other_professional_cannot_verify(self):
        self._try(make_professional('other@example.com', registration_number='UMDPC/2002').user)

    def test_staff_without_permission_cannot_verify(self):
        self._try(make_user('staff@example.com', role=User.Role.ADMINISTRATOR, is_staff=True))

    def test_inactive_reviewer_cannot_verify(self):
        reviewer = make_reviewer()
        reviewer.is_active = False
        reviewer.save()
        self._try(reviewer)

    def test_professional_cannot_verify_themselves(self):
        # Even a professional who also has staff access and the permission.
        user = self.pro.user
        user.is_staff = True
        user.save()
        user.user_permissions.add(Permission.objects.get(codename='review_professionalverification'))
        self._try(User.objects.get(pk=user.pk))

    def test_database_requires_checker_for_decisions(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProfessionalVerification.objects.bulk_create([ProfessionalVerification(
                professional=self.pro, registration_number='UMDPC/1001',
                professional_council='umdpc', status=Status.VERIFIED, source_reference=SOURCE,
            )])


class ExpiryTests(TestCase):
    def setUp(self):
        self.pro = make_professional()
        self.reviewer = make_reviewer()
        self.today = timezone.localdate()
        self.record = pending_for(self.pro).record_decision(
            status=Status.VERIFIED, checked_by=self.reviewer, source_reference=SOURCE,
            licence_expiry_date=self.today + timedelta(days=10),
        )

    def _on(self, day):
        return mock.patch('django.utils.timezone.localdate', return_value=day)

    def test_current_until_expiry_date_inclusive(self):
        with self._on(self.today + timedelta(days=10)):
            self.assertTrue(is_professional_verified(self.pro))

    def test_expired_licence_not_current(self):
        with self._on(self.today + timedelta(days=11)):
            self.record.refresh_from_db()
            self.assertFalse(self.record.is_current)
            self.assertFalse(is_professional_verified(self.pro))
            self.assertFalse(verified_professionals().exists())

    def test_cannot_verify_already_expired_licence(self):
        other = make_professional('nurse@example.com', registration_number='UMDPC/3003')
        with self.assertRaises(ValidationError) as ctx:
            pending_for(other).record_decision(
                status=Status.VERIFIED, checked_by=self.reviewer, source_reference=SOURCE,
                licence_expiry_date=self.today - timedelta(days=1),
            )
        self.assertIn('licence_expiry_date', ctx.exception.message_dict)

    def test_expire_command_marks_expired_and_reopens_check(self):
        with self._on(self.today + timedelta(days=11)):
            out = StringIO()
            call_command('expire_verifications', stdout=out)
            self.assertIn('1 verification(s) marked as expired', out.getvalue())
            self.assertEqual(expire_lapsed_verifications(), 0)  # nothing left to expire
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, Status.EXPIRED)
        self.assertEqual(self.record.checked_by, self.reviewer)  # original decision kept
        self.assertEqual(pending_for(self.pro).registration_number, 'UMDPC/1001')
        self.assertEqual(self.pro.verification_records.count(), 2)
        self.assertFalse(is_professional_verified(self.pro))


class HistoryTests(TestCase):
    def setUp(self):
        self.pro = make_professional()
        self.reviewer = make_reviewer()
        self.verified = pending_for(self.pro).record_decision(
            status=Status.VERIFIED, checked_by=self.reviewer, source_reference=SOURCE,
        )

    def test_decided_record_cannot_be_edited(self):
        self.verified.verification_notes = 'Changed my mind'
        with self.assertRaises(ValidationError):
            self.verified.save()

    def test_decided_record_cannot_be_reopened_or_rejected(self):
        for status in (Status.PENDING, Status.UNDER_REVIEW, Status.REJECTED):
            record = ProfessionalVerification.objects.get(pk=self.verified.pk)
            record.status = status
            with self.subTest(status=status), self.assertRaises(ValidationError):
                record.save()

    def test_records_cannot_be_deleted(self):
        with self.assertRaises(ValidationError):
            self.verified.delete()
        self.assertTrue(ProfessionalVerification.objects.filter(pk=self.verified.pk).exists())

    def test_changing_registration_number_requires_new_verification(self):
        self.pro.registration_number = 'UMDPC/9999'
        self.pro.save()
        self.assertFalse(is_professional_verified(self.pro))
        self.verified.refresh_from_db()
        self.assertEqual(self.verified.status, Status.VERIFIED)  # old decision preserved
        self.assertEqual(self.verified.registration_number, 'UMDPC/1001')
        self.assertFalse(self.verified.is_current)
        self.assertEqual(pending_for(self.pro).registration_number, 'UMDPC/9999')
        self.assertEqual(self.pro.verification_records.count(), 2)

    def test_changing_council_requires_new_verification(self):
        self.pro.professional_council = ProfessionalProfile.ProfessionalCouncil.AHPC
        self.pro.save()
        self.assertFalse(is_professional_verified(self.pro))
        self.assertEqual(pending_for(self.pro).professional_council, 'ahpc')

    def test_outdated_details_cannot_be_verified(self):
        self.pro.registration_number = 'UMDPC/9999'
        self.pro.save()
        stale = ProfessionalVerification.objects.create(
            professional=self.pro, registration_number='UMDPC/1001', professional_council='umdpc',
        )
        with self.assertRaises(ValidationError):
            stale.record_decision(status=Status.VERIFIED, checked_by=self.reviewer, source_reference=SOURCE)

    def test_details_on_a_record_cannot_change(self):
        record = pending_for(make_professional('n@example.com', registration_number='UMDPC/4004'))
        record.registration_number = 'UMDPC/5005'
        with self.assertRaises(ValidationError):
            record.save()

    def test_history_of_multiple_decisions(self):
        self.pro.registration_number = 'UMDPC/9999'
        self.pro.save()
        pending_for(self.pro).record_decision(
            status=Status.REJECTED, checked_by=self.reviewer, source_reference=SOURCE, notes='Not on portal.'
        )
        statuses = list(self.pro.verification_records.order_by('created_at').values_list('status', flat=True))
        self.assertEqual(statuses, [Status.VERIFIED, Status.REJECTED])

    def test_deleting_professional_keeps_history(self):
        self.pro.user.delete()
        record = ProfessionalVerification.objects.get(pk=self.verified.pk)
        self.assertIsNone(record.professional)
        self.assertEqual(record.registration_number, 'UMDPC/1001')
        self.assertEqual(record.status, Status.VERIFIED)
        self.assertFalse(record.is_current)


class HospitalIndependenceTests(TestCase):
    def test_hospital_approval_and_affiliation_do_not_verify(self):
        pro = make_professional()
        hospital = Hospital.objects.create(
            name='Test Hospital', facility_type=Hospital.FacilityType.GENERAL_HOSPITAL,
            email='info@test.ug', phone_number='+256414000000', district='Kampala', address='Main St',
        )
        hospital.approve()
        HospitalAffiliation.objects.create(
            hospital=hospital, professional=pro, position='Medical Officer', start_date=date(2024, 1, 1),
        ).approve()
        self.assertFalse(is_professional_verified(pro))
        self.assertEqual(pending_for(pro).status, Status.PENDING)


class AdminTests(TestCase):
    URL = '/admin/verification/professionalverification/'

    def setUp(self):
        self.pro = make_professional()
        self.record = pending_for(self.pro)
        self.reviewer = make_reviewer()
        self.reviewer.user_permissions.add(*Permission.objects.filter(
            codename__in=['view_professionalverification', 'change_professionalverification',
                          'add_professionalverification', 'delete_professionalverification'],
        ))
        self.staff = make_user('staff@example.com', role=User.Role.ADMINISTRATOR, is_staff=True)
        self.staff.user_permissions.add(*Permission.objects.filter(
            codename__in=['view_professionalverification', 'change_professionalverification'],
        ))

    def _decision(self, **overrides):
        data = {
            'status': Status.VERIFIED,
            'verification_method': 'manual_portal_check',
            'source_reference': SOURCE,
            'verification_notes': '',
            'licence_expiry_date': '',
        }
        data.update(overrides)
        return data

    def test_list_search_filters_load(self):
        self.client.force_login(self.reviewer)
        for query in ('', '?q=doc@example', '?q=Test+User', '?q=UMDPC/1001',
                      '?professional_council=umdpc', '?status=pending'):
            with self.subTest(query=query):
                response = self.client.get(self.URL + query)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'UMDPC/1001')

    def test_reviewer_records_decision_and_is_stamped(self):
        self.client.force_login(self.reviewer)
        response = self.client.post(f'{self.URL}{self.record.pk}/change/', self._decision())
        self.assertEqual(response.status_code, 302)
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, Status.VERIFIED)
        self.assertEqual(self.record.checked_by, self.reviewer)
        self.assertIsNotNone(self.record.checked_at)

    def test_invalid_decision_shows_errors_not_crash(self):
        self.client.force_login(self.reviewer)
        response = self.client.post(
            f'{self.URL}{self.record.pk}/change/', self._decision(status=Status.REJECTED)
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Explain why the verification was rejected')
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, Status.PENDING)

    def test_staff_without_permission_cannot_record_decision(self):
        self.client.force_login(self.staff)
        page = self.client.get(f'{self.URL}{self.record.pk}/change/')
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, 'name="status"')
        self.client.post(f'{self.URL}{self.record.pk}/change/', self._decision())
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, Status.PENDING)
        self.assertNotContains(self.client.get(self.URL), 'mark_under_review')

    def test_professional_cannot_verify_themselves_in_admin(self):
        user = self.pro.user
        user.is_staff = True
        user.save()
        user.user_permissions.set(self.reviewer.user_permissions.all())
        self.client.force_login(user)
        response = self.client.post(f'{self.URL}{self.record.pk}/change/', self._decision())
        self.assertContains(response, 'Professionals cannot verify themselves')
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, Status.PENDING)

    def test_no_deletion_and_decided_records_locked(self):
        self.record.record_decision(status=Status.VERIFIED, checked_by=self.reviewer, source_reference=SOURCE)
        self.client.force_login(self.reviewer)
        page = self.client.get(f'{self.URL}{self.record.pk}/change/')
        self.assertNotContains(page, 'name="status"')
        self.assertNotContains(page, '/delete/')
        self.assertEqual(self.client.get(f'{self.URL}{self.record.pk}/delete/').status_code, 403)

    def test_history_and_checker_shown(self):
        self.record.record_decision(
            status=Status.REJECTED, checked_by=self.reviewer, source_reference=SOURCE, notes='No match.'
        )
        newer = ProfessionalVerification.objects.create(professional=self.pro)
        self.client.force_login(self.reviewer)
        page = self.client.get(f'{self.URL}{newer.pk}/change/')
        self.assertContains(page, 'Rejected')
        self.assertContains(page, 'reviewer@example.com')
        self.assertContains(page, OFFICIAL_PORTAL_URL)

    def test_mark_under_review_action(self):
        self.client.force_login(self.reviewer)
        self.client.post(self.URL, {'action': 'mark_under_review', '_selected_action': [self.record.pk]})
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, Status.UNDER_REVIEW)
        self.assertEqual(self.record.checked_by, self.reviewer)
