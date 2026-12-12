"""
Tests for the public registration, login, logout and password reset pages,
and for role-based access to the dashboards.
"""

import re

from django.contrib.auth import SESSION_KEY
from django.core import mail
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from patients.models import PatientProfile
from professionals.models import ProfessionalProfile
from verification.models import ProfessionalVerification, VerificationStatus
from verification.services import is_professional_verified

from .forms import normalize_phone_number
from .models import User

PASSWORD = 'Sunrise-Clinic-2026!'

PATIENT_DATA = {
    'first_name': 'Amina',
    'last_name': 'Nakato',
    'email': 'Amina.Nakato@Example.com',
    'phone_number': '0712 345 678',
    'district': 'Kampala',
    'password1': PASSWORD,
    'password2': PASSWORD,
}

PROFESSIONAL_DATA = {
    'first_name': 'Grace',
    'last_name': 'Akello',
    'email': 'grace.akello@example.com',
    'phone_number': '+256772000111',
    'professional_title': ProfessionalProfile.ProfessionalTitle.NURSE,
    'professional_council': ProfessionalProfile.ProfessionalCouncil.UNMC,
    'registration_number': ' unmc/12345 ',
    'qualification': 'Diploma in Nursing',
    'years_of_experience': '6',
    'district': 'Wakiso',
    'password1': PASSWORD,
    'password2': PASSWORD,
}


def make_user(email, role, **extra):
    return User.objects.create_user(
        email=email, password=PASSWORD, first_name='Test', last_name='User', role=role, **extra,
    )


def make_professional(email='pro@example.com', registration_number='UNMC/999'):
    user = make_user(email, User.Role.HEALTHCARE_PROFESSIONAL)
    ProfessionalProfile.objects.create(
        user=user,
        professional_title=ProfessionalProfile.ProfessionalTitle.NURSE,
        professional_council=ProfessionalProfile.ProfessionalCouncil.UNMC,
        registration_number=registration_number,
        qualification='Diploma in Nursing',
        years_of_experience=3,
        district='Kampala',
        practice_type=ProfessionalProfile.PracticeType.INDEPENDENT,
    )
    return user


class AuthTestCase(TestCase):
    patient_url = reverse('accounts:register-patient')
    professional_url = reverse('accounts:register-professional')
    login_url = reverse('accounts:login')
    logout_url = reverse('accounts:logout')
    patient_dashboard = reverse('patients:dashboard')
    professional_dashboard = reverse('professionals:dashboard')

    def logged_in_user_id(self):
        return self.client.session.get(SESSION_KEY)


# -- Registration -----------------------------------------------------------


class RegistrationPageTests(AuthTestCase):
    def test_registration_pages_load_with_csrf_token(self):
        self.assertEqual(self.client.get(reverse('accounts:register')).status_code, 200)
        for url in (self.patient_url, self.professional_url):
            self.assertContains(self.client.get(url), 'csrfmiddlewaretoken')

    def test_choice_page_links_to_both_forms(self):
        response = self.client.get(reverse('accounts:register'))
        self.assertContains(response, self.patient_url)
        self.assertContains(response, self.professional_url)

    def test_professional_form_uses_the_model_choices(self):
        response = self.client.get(self.professional_url)
        form = response.context['profile_form']
        offered = {value for value, _ in form.fields['professional_title'].choices if value}
        self.assertEqual(offered, set(ProfessionalProfile.ProfessionalTitle.values))
        councils = {value for value, _ in form.fields['professional_council'].choices if value}
        self.assertEqual(councils, set(ProfessionalProfile.ProfessionalCouncil.values))

    def test_signed_in_user_is_sent_to_their_dashboard(self):
        self.client.force_login(make_user('p@example.com', User.Role.PATIENT))
        for url in (reverse('accounts:register'), self.patient_url, self.professional_url):
            self.assertRedirects(
                self.client.get(url), reverse('accounts:dashboard'), fetch_redirect_response=False,
            )


class PatientRegistrationTests(AuthTestCase):
    def test_successful_registration(self):
        response = self.client.post(self.patient_url, PATIENT_DATA, follow=True)

        user = User.objects.get(email='amina.nakato@example.com')  # stored in lower case
        self.assertEqual(user.role, User.Role.PATIENT)
        self.assertEqual(user.first_name, 'Amina')
        self.assertEqual(user.phone_number, '+256712345678')
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        # The password is hashed by Django, never stored as typed.
        self.assertNotEqual(user.password, PASSWORD)
        self.assertTrue(user.check_password(PASSWORD))
        self.assertEqual(PatientProfile.objects.get(user=user).district, 'Kampala')

        # Signed in and sent to the patient dashboard with a success message.
        self.assertEqual(int(self.logged_in_user_id()), user.pk)
        self.assertRedirects(response, self.patient_dashboard)
        self.assertContains(response, 'Your patient account has been created')

    def test_role_and_staff_flags_cannot_be_set_through_the_form(self):
        data = {
            **PATIENT_DATA,
            'role': User.Role.ADMINISTRATOR,
            'is_staff': 'on',
            'is_superuser': 'on',
        }
        self.client.post(self.patient_url, data)
        user = User.objects.get(email='amina.nakato@example.com')
        self.assertEqual(user.role, User.Role.PATIENT)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_duplicate_email_is_rejected_whatever_its_case(self):
        make_user('amina.nakato@example.com', User.Role.PATIENT)
        response = self.client.post(self.patient_url, PATIENT_DATA)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'An account with this email address already exists')
        self.assertEqual(User.objects.filter(email__iexact='amina.nakato@example.com').count(), 1)
        self.assertFalse(PatientProfile.objects.exists())
        self.assertIsNone(self.logged_in_user_id())

    def test_password_mismatch_is_rejected(self):
        response = self.client.post(self.patient_url, {**PATIENT_DATA, 'password2': 'Different-2026!'})
        self.assertContains(response, 'The two password fields didn’t match.')
        self.assertFalse(User.objects.exists())

    def test_weak_password_is_rejected_by_django_validators(self):
        response = self.client.post(
            self.patient_url, {**PATIENT_DATA, 'password1': 'password', 'password2': 'password'},
        )
        self.assertContains(response, 'This password is too common.')
        self.assertFalse(User.objects.exists())

    def test_invalid_data_creates_nothing_and_shows_every_error(self):
        data = {
            **PATIENT_DATA,
            'first_name': '',
            'email': 'not-an-email',
            'phone_number': '12345',
            'district': '   ',
        }
        response = self.client.post(self.patient_url, data)
        self.assertEqual(response.status_code, 200)
        account_errors = response.context['account_form'].errors
        self.assertIn('first_name', account_errors)
        self.assertIn('email', account_errors)
        self.assertIn('phone_number', account_errors)
        self.assertIn('district', response.context['profile_form'].errors)
        self.assertContains(response, 'is-invalid')
        self.assertFalse(User.objects.exists())
        self.assertFalse(PatientProfile.objects.exists())

    def test_phone_number_is_required(self):
        response = self.client.post(self.patient_url, {**PATIENT_DATA, 'phone_number': ''})
        self.assertIn('phone_number', response.context['account_form'].errors)
        self.assertFalse(User.objects.exists())

    def test_post_without_csrf_token_is_refused(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post(self.patient_url, PATIENT_DATA)
        self.assertEqual(response.status_code, 403)
        self.assertFalse(User.objects.exists())


class ProfessionalRegistrationTests(AuthTestCase):
    def test_successful_registration_is_pending_not_verified(self):
        response = self.client.post(self.professional_url, PROFESSIONAL_DATA, follow=True)

        user = User.objects.get(email='grace.akello@example.com')
        self.assertEqual(user.role, User.Role.HEALTHCARE_PROFESSIONAL)
        self.assertFalse(user.is_staff)
        self.assertTrue(user.check_password(PASSWORD))

        profile = ProfessionalProfile.objects.get(user=user)
        self.assertEqual(profile.professional_title, ProfessionalProfile.ProfessionalTitle.NURSE)
        self.assertEqual(profile.professional_council, ProfessionalProfile.ProfessionalCouncil.UNMC)
        self.assertEqual(profile.registration_number, 'UNMC/12345')  # normalised by the model
        self.assertEqual(profile.qualification, 'Diploma in Nursing')
        self.assertEqual(profile.years_of_experience, 6)
        self.assertEqual(profile.district, 'Wakiso')
        self.assertEqual(profile.practice_type, '')  # legacy field, no longer collected

        # A Pending check is opened for an administrator; nobody is verified automatically.
        records = ProfessionalVerification.objects.filter(professional=profile)
        self.assertEqual(list(records.values_list('status', flat=True)), [VerificationStatus.PENDING])
        self.assertFalse(is_professional_verified(profile))

        self.assertEqual(int(self.logged_in_user_id()), user.pk)
        self.assertRedirects(response, self.professional_dashboard)
        self.assertContains(response, 'Pending verification')
        self.assertContains(response, 'We will verify your registration details')

    def test_role_cannot_be_changed_through_the_form(self):
        self.client.post(self.professional_url, {**PROFESSIONAL_DATA, 'role': User.Role.ADMINISTRATOR, 'is_staff': 'on'})
        user = User.objects.get(email='grace.akello@example.com')
        self.assertEqual(user.role, User.Role.HEALTHCARE_PROFESSIONAL)
        self.assertFalse(user.is_staff)

    def test_duplicate_email_is_rejected(self):
        make_user('GRACE.akello@example.com', User.Role.PATIENT)
        response = self.client.post(self.professional_url, PROFESSIONAL_DATA)
        self.assertContains(response, 'An account with this email address already exists')
        self.assertFalse(ProfessionalProfile.objects.exists())

    def test_duplicate_registration_number_in_the_same_council_creates_nothing(self):
        make_professional(registration_number='UNMC/12345')
        response = self.client.post(self.professional_url, PROFESSIONAL_DATA)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'already registered with this council')
        # The account is not created without its profile.
        self.assertFalse(User.objects.filter(email='grace.akello@example.com').exists())

    def test_password_mismatch_is_rejected(self):
        response = self.client.post(self.professional_url, {**PROFESSIONAL_DATA, 'password2': 'Other-2026!'})
        self.assertContains(response, 'The two password fields didn’t match.')
        self.assertFalse(User.objects.exists())

    def test_invalid_professional_details_are_rejected(self):
        data = {
            **PROFESSIONAL_DATA,
            'professional_title': 'surgeon',  # not one of the model's choices
            'professional_council': '',
            'registration_number': '??',
            'qualification': '',
            'years_of_experience': '-1',
        }
        response = self.client.post(self.professional_url, data)
        errors = response.context['profile_form'].errors
        for field in ('professional_title', 'professional_council', 'registration_number',
                      'qualification', 'years_of_experience'):
            self.assertIn(field, errors)
        self.assertFalse(User.objects.exists())
        self.assertFalse(ProfessionalVerification.objects.exists())

    def test_practice_type_is_not_part_of_registration(self):
        # It is not a reliable sign of hospital affiliation, so it is neither
        # shown nor accepted; affiliations are requested after registering.
        response = self.client.get(self.professional_url)
        self.assertNotIn('practice_type', response.context['profile_form'].fields)
        self.assertNotContains(response, 'name="practice_type"')
        self.assertNotContains(response, 'Hospital-affiliated')

        self.client.post(self.professional_url, {
            **PROFESSIONAL_DATA, 'practice_type': ProfessionalProfile.PracticeType.HOSPITAL_AFFILIATED,
        })
        profile = ProfessionalProfile.objects.get(user__email='grace.akello@example.com')
        self.assertEqual(profile.practice_type, '')
        self.assertFalse(profile.hospital_affiliations.exists())


class PhoneNumberNormalisationTests(TestCase):
    def test_local_and_international_formats(self):
        self.assertEqual(normalize_phone_number('0712 345 678'), '+256712345678')
        self.assertEqual(normalize_phone_number('256-712-345-678'), '+256712345678')
        self.assertEqual(normalize_phone_number('+256 712 345678'), '+256712345678')
        self.assertEqual(normalize_phone_number('+44 20 7946 0958'), '+442079460958')


# -- Login and logout ---------------------------------------------------------


class LoginTests(AuthTestCase):
    def login(self, email, password=PASSWORD, **extra):
        return self.client.post(self.login_url, {'username': email, 'password': password, **extra})

    def test_login_page_loads(self):
        response = self.client.get(self.login_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Email address')
        self.assertContains(response, reverse('accounts:password-reset'))

    def test_patient_is_redirected_to_patient_dashboard(self):
        user = make_user('patient@example.com', User.Role.PATIENT)
        response = self.login('Patient@Example.com')  # email is case-insensitive
        self.assertRedirects(response, reverse('accounts:dashboard'), fetch_redirect_response=False)
        self.assertRedirects(self.client.get(reverse('accounts:dashboard')), self.patient_dashboard)
        self.assertEqual(int(self.logged_in_user_id()), user.pk)

    def test_professional_is_redirected_to_professional_dashboard(self):
        make_professional('pro@example.com')
        self.login('pro@example.com')
        self.assertRedirects(self.client.get(reverse('accounts:dashboard')), self.professional_dashboard)

    def test_staff_administrator_is_redirected_to_the_administrator_dashboard(self):
        User.objects.create_superuser(email='admin@example.com', password=PASSWORD, first_name='A', last_name='B')
        self.login('admin@example.com')
        self.assertRedirects(self.client.get(reverse('accounts:dashboard')), reverse('administration:dashboard'))

    def test_other_staff_are_redirected_to_the_django_admin(self):
        User.objects.create_user(
            'staff@example.com', PASSWORD, first_name='S', last_name='T',
            role=User.Role.PATIENT, is_staff=True,
        )
        self.login('staff@example.com')
        self.assertRedirects(
            self.client.get(reverse('accounts:dashboard')), reverse('admin:index'),
            fetch_redirect_response=False,
        )

    def test_administrator_without_staff_access_goes_home_with_a_message(self):
        make_user('admin-role@example.com', User.Role.ADMINISTRATOR)
        self.login('admin-role@example.com')
        response = self.client.get(reverse('accounts:dashboard'), follow=True)
        self.assertRedirects(response, reverse('home'))
        self.assertContains(response, 'does not have access to a dashboard')

    def test_wrong_password_is_refused_with_a_generic_message(self):
        make_user('patient@example.com', User.Role.PATIENT)
        response = self.login('patient@example.com', 'wrong-password')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'The email address or password is incorrect.')
        self.assertIsNone(self.logged_in_user_id())

    def test_unknown_email_gets_the_same_message(self):
        response = self.login('nobody@example.com')
        self.assertContains(response, 'The email address or password is incorrect.')
        self.assertIsNone(self.logged_in_user_id())

    def test_inactive_account_cannot_log_in(self):
        make_user('inactive@example.com', User.Role.PATIENT, is_active=False)
        self.login('inactive@example.com')
        self.assertIsNone(self.logged_in_user_id())

    def test_safe_next_url_is_followed_and_external_one_ignored(self):
        make_user('patient@example.com', User.Role.PATIENT)
        response = self.login('patient@example.com', next=self.patient_dashboard)
        self.assertRedirects(response, self.patient_dashboard)

        self.client.logout()
        response = self.login('patient@example.com', next='https://evil.example.com/')
        self.assertRedirects(response, reverse('accounts:dashboard'), fetch_redirect_response=False)

    def test_signed_in_user_visiting_login_is_redirected(self):
        self.client.force_login(make_user('patient@example.com', User.Role.PATIENT))
        self.assertRedirects(
            self.client.get(self.login_url), reverse('accounts:dashboard'), fetch_redirect_response=False,
        )


class LogoutTests(AuthTestCase):
    def setUp(self):
        self.user = make_user('patient@example.com', User.Role.PATIENT)
        self.client.force_login(self.user)

    def test_logout_signs_out_and_returns_home(self):
        response = self.client.post(self.logout_url, follow=True)
        self.assertRedirects(response, reverse('home'))
        self.assertContains(response, 'You have been logged out.')
        self.assertIsNone(self.logged_in_user_id())
        # The dashboard now asks for login again.
        self.assertRedirects(
            self.client.get(self.patient_dashboard),
            f'{self.login_url}?next={self.patient_dashboard}',
        )

    def test_logout_by_get_is_not_allowed(self):
        self.assertEqual(self.client.get(self.logout_url).status_code, 405)
        self.assertIsNotNone(self.logged_in_user_id())

    def test_logout_needs_a_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(self.logout_url).status_code, 403)

    def test_navbar_logs_out_with_a_post_form(self):
        response = self.client.get(reverse('home'))
        self.assertContains(response, f'action="{self.logout_url}"')
        self.assertContains(response, 'My dashboard')


# -- Password reset -----------------------------------------------------------


class PasswordResetTests(AuthTestCase):
    reset_url = reverse('accounts:password-reset')

    def test_full_reset_workflow(self):
        user = make_user('patient@example.com', User.Role.PATIENT)

        response = self.client.post(self.reset_url, {'email': 'Patient@Example.com'})
        self.assertRedirects(response, reverse('accounts:password-reset-done'))
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertEqual(email.to, ['patient@example.com'])
        self.assertEqual(email.subject, 'Reset your EasyDoctor password')

        link = re.search(r'http://testserver(/accounts/password-reset/\S+/\S+/)', email.body).group(1)
        # Django swaps the token in the link for a session value, then shows the form.
        response = self.client.get(link, follow=True)
        self.assertContains(response, 'Choose a new password')
        set_password_url = response.redirect_chain[-1][0]

        new_password = 'Mountain-View-2027!'
        response = self.client.post(
            set_password_url, {'new_password1': new_password, 'new_password2': new_password},
        )
        self.assertRedirects(response, reverse('accounts:password-reset-complete'))

        user.refresh_from_db()
        self.assertTrue(user.check_password(new_password))
        self.assertFalse(user.check_password(PASSWORD))

        # The link cannot be used twice.
        response = self.client.get(link, follow=True)
        self.assertContains(response, 'This link has expired')

    def test_unknown_email_gets_the_same_response_and_no_email(self):
        response = self.client.post(self.reset_url, {'email': 'nobody@example.com'})
        self.assertRedirects(response, reverse('accounts:password-reset-done'))
        self.assertEqual(len(mail.outbox), 0)

    def test_new_password_mismatch_is_rejected(self):
        make_user('patient@example.com', User.Role.PATIENT)
        self.client.post(self.reset_url, {'email': 'patient@example.com'})
        link = re.search(r'http://testserver(/accounts/password-reset/\S+/\S+/)', mail.outbox[0].body).group(1)
        set_password_url = self.client.get(link, follow=True).redirect_chain[-1][0]
        response = self.client.post(
            set_password_url, {'new_password1': 'Mountain-View-2027!', 'new_password2': 'Other-2027!'},
        )
        self.assertContains(response, 'The two password fields didn’t match.')

    def test_invalid_link_is_refused(self):
        response = self.client.get(
            reverse('accounts:password-reset-confirm', kwargs={'uidb64': 'MQ', 'token': 'bad-token'}),
        )
        self.assertContains(response, 'This link has expired')


# -- Dashboards and role-based access ------------------------------------------


class DashboardAccessTests(AuthTestCase):
    def setUp(self):
        self.patient = make_user('patient@example.com', User.Role.PATIENT)
        PatientProfile.objects.create(user=self.patient, district='Kampala')
        self.professional = make_professional('pro@example.com')
        self.staff = User.objects.create_superuser(
            email='admin@example.com', password=PASSWORD, first_name='A', last_name='B',
        )

    def test_anonymous_visitors_are_sent_to_login(self):
        for url in (self.patient_dashboard, self.professional_dashboard, reverse('accounts:dashboard')):
            response = self.client.get(url)
            self.assertRedirects(response, f'{self.login_url}?next={url}')

    def test_each_role_can_open_its_own_dashboard(self):
        self.client.force_login(self.patient)
        response = self.client.get(self.patient_dashboard)
        self.assertContains(response, 'Welcome, Test')
        self.assertContains(self.client.get(reverse('patients:profile')), 'Kampala')

        self.client.force_login(self.professional)
        self.assertContains(self.client.get(self.professional_dashboard), 'Pending verification')

    def test_patient_cannot_open_professional_dashboard(self):
        self.client.force_login(self.patient)
        response = self.client.get(self.professional_dashboard)
        self.assertEqual(response.status_code, 403)
        self.assertNotContains(response, 'UNMC/999', status_code=403)

    def test_professional_cannot_open_patient_dashboard(self):
        self.client.force_login(self.professional)
        self.assertEqual(self.client.get(self.patient_dashboard).status_code, 403)

    def test_staff_cannot_open_role_dashboards(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.patient_dashboard).status_code, 403)
        self.assertEqual(self.client.get(self.professional_dashboard).status_code, 403)

    def test_dashboards_are_not_cached(self):
        self.client.force_login(self.patient)
        response = self.client.get(self.patient_dashboard)
        self.assertIn('no-store', response.headers['Cache-Control'])

    def test_verified_professional_sees_verified_status(self):
        profile = self.professional.professional_profile
        record = ProfessionalVerification.objects.get(professional=profile)
        record.status = VerificationStatus.VERIFIED
        record.checked_by = self.staff
        record.source_reference = 'Checked on the official portal'
        record.checked_at = timezone.now()
        record.save()
        self.assertTrue(is_professional_verified(profile))

        self.client.force_login(self.professional)
        response = self.client.get(self.professional_dashboard)
        self.assertContains(response, 'Your registration has been verified.')
