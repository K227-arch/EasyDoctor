import io
import shutil
import tempfile

from django.contrib.auth import authenticate, get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from PIL import Image

from patients.models import PatientProfile

from .models import ProfessionalProfile

User = get_user_model()
Title = ProfessionalProfile.ProfessionalTitle
Council = ProfessionalProfile.ProfessionalCouncil
Practice = ProfessionalProfile.PracticeType

# These users exist only in the temporary test database.


def make_user(email, role=User.Role.HEALTHCARE_PROFESSIONAL):
    return User.objects.create_user(
        email, 'S3cure-pass!', first_name='Test', last_name='User', role=role
    )


def profile_data(**overrides):
    data = {
        'professional_title': Title.DOCTOR,
        'registration_number': 'UMDPC/12345',
        'professional_council': Council.UMDPC,
        'qualification': 'MBChB',
        'years_of_experience': 5,
        'district': 'Kampala',
        'practice_type': Practice.INDEPENDENT,
    }
    data.update(overrides)
    return data


def image_file(name='photo.png', fmt='PNG', size=(10, 10)):
    buffer = io.BytesIO()
    Image.new('RGB', size).save(buffer, fmt)
    return SimpleUploadedFile(name, buffer.getvalue(), content_type=f'image/{fmt.lower()}')


class ProfessionalProfileModelTests(TestCase):
    def setUp(self):
        self.pro = make_user('doctor@example.com')

    def test_create_profile_for_professional_user(self):
        profile = ProfessionalProfile.objects.create(
            user=self.pro, bio='Family physician.', address='Plot 5, Kampala Road',
            **profile_data(),
        )
        profile.refresh_from_db()
        self.assertEqual(profile.user, self.pro)
        self.assertEqual(profile.practice_type, Practice.INDEPENDENT)
        self.assertIsNotNone(profile.created_at)
        self.assertIsNotNone(profile.updated_at)

    def test_optional_fields_can_be_empty(self):
        profile = ProfessionalProfile.objects.create(user=self.pro, **profile_data())
        self.assertEqual(profile.bio, '')
        self.assertEqual(profile.address, '')
        self.assertFalse(profile.profile_picture)

    def test_reverse_relation_from_user(self):
        profile = ProfessionalProfile.objects.create(user=self.pro, **profile_data())
        self.assertEqual(User.objects.get(pk=self.pro.pk).professional_profile, profile)

    def test_user_cannot_have_two_profiles(self):
        ProfessionalProfile.objects.create(user=self.pro, **profile_data())
        with self.assertRaises(ValidationError):
            ProfessionalProfile.objects.create(
                user=self.pro, **profile_data(registration_number='UMDPC/99999')
            )
        self.assertEqual(ProfessionalProfile.objects.filter(user=self.pro).count(), 1)

    def test_database_enforces_one_profile_per_user(self):
        # bulk_create skips model validation, so this reaches PostgreSQL directly.
        ProfessionalProfile.objects.create(user=self.pro, **profile_data())
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProfessionalProfile.objects.bulk_create([
                ProfessionalProfile(user=self.pro, **profile_data(registration_number='UMDPC/99999'))
            ])

    def test_patient_cannot_have_professional_profile(self):
        patient = make_user('patient@example.com', role=User.Role.PATIENT)
        with self.assertRaises(ValidationError) as ctx:
            ProfessionalProfile.objects.create(user=patient, **profile_data())
        self.assertIn('user', ctx.exception.message_dict)
        self.assertFalse(ProfessionalProfile.objects.exists())

    def test_administrator_cannot_have_professional_profile(self):
        admin = make_user('admin@example.com', role=User.Role.ADMINISTRATOR)
        with self.assertRaises(ValidationError):
            ProfessionalProfile.objects.create(user=admin, **profile_data())

    def test_profile_requires_a_user(self):
        with self.assertRaises(ValidationError):
            ProfessionalProfile.objects.create(**profile_data())

    def test_updating_profile_keeps_role(self):
        profile = ProfessionalProfile.objects.create(user=self.pro, **profile_data())
        profile.bio = 'Now also offering telemedicine.'
        profile.practice_type = Practice.HOSPITAL_AFFILIATED
        profile.years_of_experience = 6
        profile.save()
        self.pro.refresh_from_db()
        self.assertEqual(self.pro.role, User.Role.HEALTHCARE_PROFESSIONAL)
        self.assertEqual(ProfessionalProfile.objects.get().years_of_experience, 6)

    def test_registration_number_is_normalized(self):
        profile = ProfessionalProfile.objects.create(
            user=self.pro, **profile_data(registration_number='  umdpc/12345 ')
        )
        self.assertEqual(profile.registration_number, 'UMDPC/12345')

    def test_invalid_registration_numbers_rejected(self):
        for bad in ('', 'AB', 'NODIGITS', '/12345', '12345/', 'UMDPC#123', 'X' * 50 + '1'):
            with self.subTest(bad=bad), self.assertRaises(ValidationError) as ctx:
                ProfessionalProfile.objects.create(
                    user=self.pro, **profile_data(registration_number=bad)
                )
            self.assertIn('registration_number', ctx.exception.message_dict)

    def test_registration_number_unique_within_council(self):
        ProfessionalProfile.objects.create(user=self.pro, **profile_data())
        other = make_user('doctor2@example.com')
        with self.assertRaises(ValidationError):
            ProfessionalProfile.objects.create(
                user=other, **profile_data(registration_number='umdpc/12345')
            )

    def test_same_number_allowed_in_different_councils(self):
        ProfessionalProfile.objects.create(user=self.pro, **profile_data(registration_number='12345'))
        nurse = make_user('nurse@example.com')
        ProfessionalProfile.objects.create(
            user=nurse,
            **profile_data(
                professional_title=Title.NURSE, professional_council=Council.UNMC,
                registration_number='12345', qualification='Diploma in Nursing',
            ),
        )
        self.assertEqual(ProfessionalProfile.objects.filter(registration_number='12345').count(), 2)

    def test_practice_type_is_optional_legacy_data(self):
        # No longer collected, so it may be blank; existing values are kept.
        blank = ProfessionalProfile.objects.create(user=self.pro, **profile_data(practice_type=''))
        self.assertEqual(blank.practice_type, '')
        other = ProfessionalProfile.objects.create(
            user=make_user('doctor3@example.com'), **profile_data(registration_number='UMDPC/999'),
        )
        other.refresh_from_db()
        self.assertEqual(other.practice_type, Practice.INDEPENDENT)

    def test_choices_and_ranges_validated(self):
        bad_values = [
            {'professional_title': 'surgeon-general'},
            {'professional_council': 'fake'},
            {'practice_type': 'mobile'},
            {'years_of_experience': 71},
            {'years_of_experience': -1},
            {'district': '   '},
            {'qualification': ''},
            {'bio': 'x' * 1001},
        ]
        for bad in bad_values:
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                ProfessionalProfile.objects.create(user=self.pro, **profile_data(**bad))

    def test_not_verified_by_submitting_registration_number(self):
        # The profile itself must have no field that marks a professional as
        # verified; verification lives in the separate `verification` app
        # (its reverse relation is not a column on this table).
        field_names = {f.name for f in ProfessionalProfile._meta.concrete_fields}
        self.assertFalse(any('verif' in name for name in field_names))

    def test_deleting_user_deletes_profile(self):
        ProfessionalProfile.objects.create(user=self.pro, **profile_data())
        self.pro.delete()
        self.assertFalse(ProfessionalProfile.objects.exists())


class ProfilePictureTests(TestCase):
    def setUp(self):
        self.media_root = tempfile.mkdtemp()
        self.override = override_settings(MEDIA_ROOT=self.media_root)
        self.override.enable()
        self.pro = make_user('doctor@example.com')

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.media_root, ignore_errors=True)

    def test_valid_picture_saved_with_random_name(self):
        profile = ProfessionalProfile.objects.create(
            user=self.pro, profile_picture=image_file('Dr Jane Doe.png'), **profile_data()
        )
        self.assertTrue(profile.profile_picture.name.startswith('professionals/profile_pictures/'))
        self.assertNotIn('Jane', profile.profile_picture.name)
        self.assertTrue(profile.profile_picture.name.endswith('.png'))

    def test_profile_with_stored_picture_can_be_updated(self):
        profile = ProfessionalProfile.objects.create(
            user=self.pro, profile_picture=image_file(), **profile_data()
        )
        profile = ProfessionalProfile.objects.get(pk=profile.pk)
        profile.bio = 'Updated bio.'
        profile.save()
        self.assertEqual(ProfessionalProfile.objects.get().bio, 'Updated bio.')

    def test_non_image_rejected(self):
        fake = SimpleUploadedFile('photo.png', b'not really an image', content_type='image/png')
        with self.assertRaises(ValidationError):
            ProfessionalProfile.objects.create(user=self.pro, profile_picture=fake, **profile_data())

    def test_disallowed_extension_rejected(self):
        with self.assertRaises(ValidationError):
            ProfessionalProfile.objects.create(
                user=self.pro, profile_picture=image_file('photo.gif', fmt='GIF'), **profile_data()
            )

    def test_oversized_picture_rejected(self):
        big = image_file()
        big.size = 3 * 1024 * 1024
        with self.assertRaises(ValidationError):
            ProfessionalProfile.objects.create(user=self.pro, profile_picture=big, **profile_data())


class ExistingAccountsStillWorkTests(TestCase):
    """Adding professionals must not affect patient or administrator accounts."""

    def test_patient_account_and_profile_unaffected(self):
        patient = make_user('patient@example.com', role=User.Role.PATIENT)
        PatientProfile.objects.create(user=patient, district='Gulu')
        self.assertEqual(authenticate(email='patient@example.com', password='S3cure-pass!'), patient)
        self.assertEqual(patient.patient_profile.district, 'Gulu')
        self.assertFalse(hasattr(patient, 'professional_profile'))

    def test_administrator_can_use_admin(self):
        User.objects.create_superuser(
            'admin@example.com', 'S3cure-pass!', first_name='Ad', last_name='Min'
        )
        self.assertTrue(self.client.login(email='admin@example.com', password='S3cure-pass!'))
        for url in ('/admin/', '/admin/accounts/user/', '/admin/patients/patientprofile/'):
            self.assertEqual(self.client.get(url).status_code, 200, url)


class ProfessionalProfileAdminTests(TestCase):
    def setUp(self):
        admin = User.objects.create_superuser(
            'admin@example.com', 'S3cure-pass!', first_name='Ad', last_name='Min'
        )
        self.client.force_login(admin)
        self.pro = make_user('doctor@example.com')
        self.profile = ProfessionalProfile.objects.create(user=self.pro, **profile_data())

    def test_list_search_and_filters(self):
        base = '/admin/professionals/professionalprofile/'
        for query in (
            '', '?q=doctor@example', '?q=Test+User', '?q=UMDPC/12345',
            '?professional_title=doctor', '?professional_council=umdpc',
        ):
            response = self.client.get(base + query)
            self.assertEqual(response.status_code, 200, query)
            self.assertContains(response, 'doctor@example.com')

    def test_practice_type_is_read_only_legacy_in_admin(self):
        response = self.client.get('/admin/professionals/professionalprofile/')
        self.assertNotContains(response, 'By practice type')
        response = self.client.get(f'/admin/professionals/professionalprofile/{self.profile.pk}/change/')
        self.assertNotContains(response, 'name="practice_type"')  # shown, not editable
        self.assertContains(response, 'Independent')  # the stored value is kept and visible

    def test_change_page_links_to_user_account(self):
        response = self.client.get(f'/admin/professionals/professionalprofile/{self.profile.pk}/change/')
        self.assertContains(response, f'/admin/accounts/user/{self.pro.pk}/change/')

    def test_add_page_loads(self):
        self.assertEqual(self.client.get('/admin/professionals/professionalprofile/add/').status_code, 200)
