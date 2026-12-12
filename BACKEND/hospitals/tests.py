import io
import shutil
import tempfile
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image

from professionals.models import ProfessionalProfile

from .models import ApprovalStatus, Hospital, HospitalAffiliation

User = get_user_model()

# All records below exist only in the temporary test database.
# Test users get no password (password=None): hashing is slow and these
# tests log in with force_login instead.


def make_hospital(name='Mulago Hospital', **overrides):
    data = {
        'name': name,
        'facility_type': Hospital.FacilityType.NATIONAL_REFERRAL,
        'email': 'info@example-hospital.ug',
        'phone_number': '+256414123456',
        'district': 'Kampala',
        'address': 'Upper Mulago Hill Road',
    }
    data.update(overrides)
    return Hospital.objects.create(**data)


_reg_counter = iter(range(10000, 99999))


def make_professional(email, practice_type=ProfessionalProfile.PracticeType.HOSPITAL_AFFILIATED):
    user = User.objects.create_user(
        email, None, first_name='Test', last_name='Pro',
        role=User.Role.HEALTHCARE_PROFESSIONAL,
    )
    return ProfessionalProfile.objects.create(
        user=user,
        professional_title=ProfessionalProfile.ProfessionalTitle.DOCTOR,
        registration_number=f'UMDPC/{next(_reg_counter)}',
        professional_council=ProfessionalProfile.ProfessionalCouncil.UMDPC,
        qualification='MBChB',
        years_of_experience=5,
        district='Kampala',
        practice_type=practice_type,
    )


def affiliate(hospital, professional, **overrides):
    data = {'position': 'Medical Officer', 'start_date': date(2024, 1, 15)}
    data.update(overrides)
    return HospitalAffiliation.objects.create(hospital=hospital, professional=professional, **data)


class HospitalModelTests(TestCase):
    def test_create_hospital_defaults_to_pending(self):
        hospital = make_hospital(
            registration_number=' moh/hf/001 ', website='https://example-hospital.ug',
            latitude=Decimal('0.338000'), longitude=Decimal('32.576000'),
            description='National referral hospital.',
        )
        hospital.refresh_from_db()
        self.assertEqual(hospital.status, ApprovalStatus.PENDING)
        self.assertFalse(hospital.is_approved)
        self.assertEqual(hospital.registration_number, 'MOH/HF/001')
        self.assertIsNotNone(hospital.created_at)
        self.assertIsNotNone(hospital.updated_at)

    def test_optional_fields_can_be_empty(self):
        hospital = make_hospital()
        self.assertEqual(hospital.registration_number, '')
        self.assertEqual(hospital.website, '')
        self.assertIsNone(hospital.latitude)
        self.assertFalse(hospital.logo)

    def test_email_is_lowercased(self):
        self.assertEqual(make_hospital(email='Info@Example.UG').email, 'info@example.ug')

    def test_duplicate_name_in_same_district_rejected(self):
        make_hospital('Mulago Hospital')
        with self.assertRaises(ValidationError):
            make_hospital('  mulago   HOSPITAL ')
        make_hospital('Mulago Hospital', district='Wakiso')  # other district is fine

    def test_duplicate_registration_number_rejected(self):
        make_hospital('A', registration_number='MOH/HF/001')
        with self.assertRaises(ValidationError):
            make_hospital('B', registration_number='moh/hf/001')

    def test_many_hospitals_without_registration_number(self):
        make_hospital('A')
        make_hospital('B')
        self.assertEqual(Hospital.objects.filter(registration_number='').count(), 2)

    def test_database_enforces_unique_registration_number(self):
        make_hospital('A', registration_number='MOH/HF/001')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Hospital.objects.bulk_create([Hospital(
                name='B', facility_type='clinic', email='b@example.ug', phone_number='+256414000000',
                district='Kampala', address='X', registration_number='MOH/HF/001',
            )])

    def test_invalid_values_rejected(self):
        bad_values = [
            {'facility_type': 'spaceship'},
            {'email': 'not-an-email'},
            {'phone_number': '0414 123456'},
            {'website': 'not a url'},
            {'district': '   '},
            {'address': ''},
            {'name': ''},
            {'registration_number': '###'},
            {'description': 'x' * 2001},
            {'latitude': Decimal('91'), 'longitude': Decimal('32')},
            {'latitude': Decimal('0.3'), 'longitude': Decimal('181')},
            {'latitude': Decimal('0.3')},  # longitude missing
            {'status': 'maybe'},
        ]
        for i, bad in enumerate(bad_values):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                make_hospital(**{'name': f'Hospital {i}', **bad})

    def test_database_rejects_half_coordinates(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Hospital.objects.bulk_create([Hospital(
                name='C', facility_type='clinic', email='c@example.ug', phone_number='+256414000000',
                district='Kampala', address='X', latitude=Decimal('0.3'),
            )])


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class HospitalLogoTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        from django.conf import settings
        shutil.rmtree(settings.MEDIA_ROOT, ignore_errors=True)

    def _png(self, name='Logo.png'):
        buffer = io.BytesIO()
        Image.new('RGB', (10, 10)).save(buffer, 'PNG')
        return SimpleUploadedFile(name, buffer.getvalue(), content_type='image/png')

    def test_valid_logo_saved_with_random_name(self):
        hospital = make_hospital(logo=self._png('Mulago Logo.png'))
        self.assertTrue(hospital.logo.name.startswith('hospitals/logos/'))
        self.assertNotIn('Mulago', hospital.logo.name)

    def test_fake_or_oversized_logo_rejected(self):
        fake = SimpleUploadedFile('logo.png', b'not an image', content_type='image/png')
        with self.assertRaises(ValidationError):
            make_hospital('A', logo=fake)
        big = self._png()
        big.size = 3 * 1024 * 1024
        with self.assertRaises(ValidationError):
            make_hospital('B', logo=big)


class HospitalApprovalTests(TestCase):
    def setUp(self):
        self.hospital = make_hospital()

    def test_approve(self):
        self.hospital.approve()
        self.hospital.refresh_from_db()
        self.assertEqual(self.hospital.status, ApprovalStatus.APPROVED)
        self.assertTrue(self.hospital.is_approved)

    def test_reject(self):
        self.hospital.reject()
        self.hospital.refresh_from_db()
        self.assertEqual(self.hospital.status, ApprovalStatus.REJECTED)

    def test_only_approved_hospitals_listed_as_verified(self):
        approved = make_hospital('Approved One')
        approved.approve()
        make_hospital('Rejected One').reject()
        self.assertEqual(list(Hospital.objects.approved()), [approved])

    def test_approving_hospital_does_not_change_professionals(self):
        pro = make_professional('doc@example.com')
        affiliate(self.hospital, pro)
        before = ProfessionalProfile.objects.values().get(pk=pro.pk)
        self.hospital.approve()
        self.assertEqual(ProfessionalProfile.objects.values().get(pk=pro.pk), before)
        # Approving the hospital does not approve the affiliation either.
        self.assertEqual(HospitalAffiliation.objects.get().status, ApprovalStatus.PENDING)


class HospitalAffiliationTests(TestCase):
    def setUp(self):
        self.hospital = make_hospital()
        self.hospital.approve()
        self.pro = make_professional('doc@example.com')

    def test_create_affiliation_defaults_to_pending(self):
        affiliation = affiliate(self.hospital, self.pro, department='Internal Medicine')
        affiliation.refresh_from_db()
        self.assertEqual(affiliation.status, ApprovalStatus.PENDING)
        self.assertEqual(affiliation.hospital, self.hospital)
        self.assertEqual(affiliation.professional, self.pro)
        self.assertIsNotNone(affiliation.created_at)
        self.assertEqual(list(self.pro.hospital_affiliations.all()), [affiliation])
        self.assertEqual(list(self.hospital.affiliations.all()), [affiliation])

    def test_one_hospital_many_professionals(self):
        pros = [self.pro, make_professional('nurse@example.com'), make_professional('mw@example.com')]
        for pro in pros:
            affiliate(self.hospital, pro)
        self.assertEqual(self.hospital.affiliations.count(), 3)
        self.assertEqual(
            {a.professional for a in self.hospital.affiliations.all()}, set(pros)
        )

    def test_one_professional_many_hospitals(self):
        second = make_hospital('Nsambya Hospital')
        third = make_hospital('Lubaga Hospital')
        for hospital in (self.hospital, second, third):
            affiliate(self.hospital if hospital is self.hospital else hospital, self.pro)
        self.assertEqual(self.pro.hospital_affiliations.count(), 3)

    def test_independent_professional_without_affiliations(self):
        independent = make_professional(
            'solo@example.com', practice_type=ProfessionalProfile.PracticeType.INDEPENDENT
        )
        affiliate(self.hospital, self.pro)
        self.assertEqual(independent.hospital_affiliations.count(), 0)
        independent.refresh_from_db()
        self.assertEqual(independent.practice_type, ProfessionalProfile.PracticeType.INDEPENDENT)

    def test_duplicate_active_affiliation_rejected(self):
        affiliate(self.hospital, self.pro)
        with self.assertRaises(ValidationError):
            affiliate(self.hospital, self.pro, position='Surgeon')

    def test_database_enforces_unique_active_affiliation(self):
        affiliate(self.hospital, self.pro)
        with self.assertRaises(IntegrityError), transaction.atomic():
            HospitalAffiliation.objects.bulk_create([HospitalAffiliation(
                hospital=self.hospital, professional=self.pro,
                position='Surgeon', start_date=date(2024, 1, 1),
            )])

    def test_can_reapply_after_rejection(self):
        first = affiliate(self.hospital, self.pro)
        first.reject()
        second = affiliate(self.hospital, self.pro)
        self.assertEqual(second.status, ApprovalStatus.PENDING)
        self.assertEqual(self.pro.hospital_affiliations.count(), 2)

    def test_approve_and_reject_workflow(self):
        affiliation = affiliate(self.hospital, self.pro)
        affiliation.approve()
        affiliation.refresh_from_db()
        self.assertEqual(affiliation.status, ApprovalStatus.APPROVED)
        affiliation.reject()
        affiliation.refresh_from_db()
        self.assertEqual(affiliation.status, ApprovalStatus.REJECTED)

    def test_cannot_approve_affiliation_at_unapproved_hospital(self):
        pending_hospital = make_hospital('Pending Hospital')
        affiliation = affiliate(pending_hospital, self.pro)
        with self.assertRaises(ValidationError):
            affiliation.approve()
        affiliation.refresh_from_db()
        self.assertEqual(affiliation.status, ApprovalStatus.PENDING)

    def test_cannot_affiliate_with_rejected_hospital(self):
        rejected = make_hospital('Rejected Hospital')
        rejected.reject()
        with self.assertRaises(ValidationError):
            affiliate(rejected, self.pro)

    def test_approved_queryset_requires_approved_hospital(self):
        affiliation = affiliate(self.hospital, self.pro)
        affiliation.approve()
        self.assertEqual(list(HospitalAffiliation.objects.approved()), [affiliation])
        self.hospital.reject()  # hospital later rejected
        self.assertFalse(HospitalAffiliation.objects.approved().exists())

    def test_approving_affiliation_does_not_verify_professional(self):
        before = ProfessionalProfile.objects.values().get(pk=self.pro.pk)
        affiliate(self.hospital, self.pro).approve()
        self.assertEqual(ProfessionalProfile.objects.values().get(pk=self.pro.pk), before)

    def test_validation(self):
        tomorrow = timezone.localdate() + timedelta(days=1)
        for bad in ({'position': '  '}, {'start_date': tomorrow}, {'status': 'maybe'}):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                affiliate(self.hospital, self.pro, **bad)
        with self.assertRaises(ValidationError):
            HospitalAffiliation.objects.create(
                professional=self.pro, position='X', start_date=date(2024, 1, 1)
            )

    def test_hospital_with_affiliations_cannot_be_deleted(self):
        affiliate(self.hospital, self.pro)
        with self.assertRaises(ProtectedError):
            self.hospital.delete()

    def test_deleting_professional_removes_affiliations(self):
        affiliate(self.hospital, self.pro)
        self.pro.user.delete()
        self.assertFalse(HospitalAffiliation.objects.exists())
        self.assertTrue(Hospital.objects.filter(pk=self.hospital.pk).exists())


class AdminPermissionTests(TestCase):
    """Only users with the review permissions may approve or reject."""

    def setUp(self):
        self.superuser = User.objects.create_superuser(
            'admin@example.com', None, first_name='Ad', last_name='Min'
        )
        # A staff member who may edit hospitals but not review them.
        self.staff = User.objects.create_user(
            'staff@example.com', None, first_name='St', last_name='Aff',
            role=User.Role.ADMINISTRATOR, is_staff=True,
        )
        self.staff.user_permissions.set(Permission.objects.filter(
            content_type__app_label='hospitals',
            codename__in=['view_hospital', 'change_hospital', 'add_hospital',
                          'view_hospitalaffiliation', 'change_hospitalaffiliation'],
        ))
        self.hospital = make_hospital()
        self.pro = make_professional('doc@example.com')

    def _action(self, url, action, objects):
        return self.client.post(url, {
            'action': action, '_selected_action': [o.pk for o in objects],
        }, follow=True)

    def test_superuser_can_approve_and_reject_hospitals(self):
        self.client.force_login(self.superuser)
        url = '/admin/hospitals/hospital/'
        self._action(url, 'approve_selected', [self.hospital])
        self.hospital.refresh_from_db()
        self.assertEqual(self.hospital.status, ApprovalStatus.APPROVED)
        self._action(url, 'reject_selected', [self.hospital])
        self.hospital.refresh_from_db()
        self.assertEqual(self.hospital.status, ApprovalStatus.REJECTED)

    def test_superuser_approves_affiliations_only_at_approved_hospitals(self):
        self.client.force_login(self.superuser)
        affiliation = affiliate(self.hospital, self.pro)
        url = '/admin/hospitals/hospitalaffiliation/'
        response = self._action(url, 'approve_selected', [affiliation])
        self.assertContains(response, 'Not approved')
        affiliation.refresh_from_db()
        self.assertEqual(affiliation.status, ApprovalStatus.PENDING)

        self.hospital.approve()
        self._action(url, 'approve_selected', [affiliation])
        affiliation.refresh_from_db()
        self.assertEqual(affiliation.status, ApprovalStatus.APPROVED)

    def test_staff_without_review_permission_cannot_approve(self):
        self.client.force_login(self.staff)
        response = self.client.get('/admin/hospitals/hospital/')
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'approve_selected')
        self._action('/admin/hospitals/hospital/', 'approve_selected', [self.hospital])
        self.hospital.refresh_from_db()
        self.assertEqual(self.hospital.status, ApprovalStatus.PENDING)

    def test_staff_without_review_permission_cannot_edit_status(self):
        self.client.force_login(self.staff)
        url = f'/admin/hospitals/hospital/{self.hospital.pk}/change/'
        response = self.client.get(url)
        self.assertNotContains(response, 'name="status"')
        data = {
            'name': 'Mulago Hospital', 'facility_type': 'national_referral',
            'email': 'info@example-hospital.ug', 'phone_number': '+256414123456',
            'district': 'Kampala', 'address': 'Upper Mulago Hill Road',
            'status': 'approved',  # should be ignored
            'affiliations-TOTAL_FORMS': '0', 'affiliations-INITIAL_FORMS': '0',
        }
        self.client.post(url, data)
        self.hospital.refresh_from_db()
        self.assertEqual(self.hospital.status, ApprovalStatus.PENDING)

    def test_reviewer_permission_grants_approval(self):
        self.staff.user_permissions.add(Permission.objects.get(codename='review_hospital'))
        self.staff = User.objects.get(pk=self.staff.pk)  # reset permission cache
        self.client.force_login(self.staff)
        self._action('/admin/hospitals/hospital/', 'approve_selected', [self.hospital])
        self.hospital.refresh_from_db()
        self.assertEqual(self.hospital.status, ApprovalStatus.APPROVED)

    def test_admin_pages_search_and_filters(self):
        self.client.force_login(self.superuser)
        affiliate(self.hospital, self.pro)
        pages = [
            '/admin/hospitals/hospital/',
            '/admin/hospitals/hospital/?q=mulago',
            '/admin/hospitals/hospital/?facility_type=national_referral&status=pending',
            '/admin/hospitals/hospital/add/',
            f'/admin/hospitals/hospital/{self.hospital.pk}/change/',
            '/admin/hospitals/hospitalaffiliation/',
            '/admin/hospitals/hospitalaffiliation/?q=mulago',
            '/admin/hospitals/hospitalaffiliation/?q=Pro',
            '/admin/hospitals/hospitalaffiliation/?status=pending',
            '/admin/hospitals/hospitalaffiliation/add/',
        ]
        for url in pages:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        # The hospital page lists its affiliated professionals.
        response = self.client.get(f'/admin/hospitals/hospital/{self.hospital.pk}/change/')
        self.assertContains(response, 'Medical Officer')
        self.assertContains(response, 'doc@example.com')


class RequestAffiliationServiceTests(TestCase):
    """hospitals.services.request_affiliation: own profile only, always Pending."""

    def setUp(self):
        from . import services
        self.services = services
        self.hospital = make_hospital(status=ApprovalStatus.APPROVED)
        self.pro = make_professional('doc@example.com')

    def request(self, user=None, hospital=None, **changes):
        data = {'position': 'Medical Officer', 'start_date': date(2024, 1, 15)}
        data.update(changes)
        return self.services.request_affiliation(
            user or self.pro.user, hospital=hospital or self.hospital, **data,
        )

    def test_creates_pending_request_for_own_profile(self):
        affiliation = self.request(department='Surgery')
        self.assertEqual((affiliation.professional, affiliation.status, affiliation.department),
                         (self.pro, ApprovalStatus.PENDING, 'Surgery'))

    def test_only_active_professionals_with_a_profile_may_request(self):
        from django.core.exceptions import PermissionDenied

        User = get_user_model()
        patient = User.objects.create_user('pat@example.com', 'S3cure-pass!', first_name='P',
                                           last_name='T', role=User.Role.PATIENT)
        no_profile = User.objects.create_user('np@example.com', 'S3cure-pass!', first_name='N',
                                              last_name='P', role=User.Role.HEALTHCARE_PROFESSIONAL)
        inactive = self.pro.user
        inactive.is_active = False
        inactive.save()
        for user in (patient, no_profile, inactive):
            with self.subTest(user=user.email), self.assertRaises(PermissionDenied):
                self.request(user=user)
        self.assertFalse(HospitalAffiliation.objects.exists())

    def test_hospital_must_be_approved_at_the_time_of_the_request(self):
        stale = Hospital.objects.get(pk=self.hospital.pk)
        Hospital.objects.filter(pk=self.hospital.pk).update(status=ApprovalStatus.PENDING)
        with self.assertRaises(ValidationError) as ctx:
            self.request(hospital=stale)  # the object in hand still says Approved
        self.assertIn('hospital', ctx.exception.message_dict)
        self.assertFalse(HospitalAffiliation.objects.exists())

    def test_duplicates_blocked_and_reapplying_after_rejection_allowed(self):
        first = self.request()
        with self.assertRaisesMessage(ValidationError, self.services.DUPLICATE_PENDING_MESSAGE):
            self.request()
        first.reject()
        second = self.request()
        self.assertEqual(second.status, ApprovalStatus.PENDING)
        second.approve()
        with self.assertRaisesMessage(ValidationError, self.services.ALREADY_APPROVED_MESSAGE):
            self.request()
        self.assertEqual(self.pro.hospital_affiliations.count(), 2)

    def test_service_has_no_way_to_set_status(self):
        with self.assertRaises(TypeError):
            self.request(status=ApprovalStatus.APPROVED)
