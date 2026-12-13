"""
Tests for the healthcare professional dashboard pages. All data is created
in the temporary test database; appointments are made and changed through
appointments.services, as the pages do.
"""

import shutil
import tempfile
from datetime import date, time, timedelta
from io import BytesIO
from unittest import mock

from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from accounts.models import User
from appointments.models import Appointment, AppointmentStatus, CancelledBy
from appointments.services import accept_appointment, request_appointment
from availability.models import AvailabilitySlot, kampala_now
from hospitals.models import ApprovalStatus, Hospital, HospitalAffiliation
from hospitals.testing import approve_affiliation
from notifications.models import Notification, NotificationType
from patients.models import PatientProfile
from services.models import HomeCareService, ProfessionalService
from verification.models import OFFICIAL_PORTAL_URL, ProfessionalVerification, VerificationStatus
from verification.services import is_professional_verified

from .models import ProfessionalProfile

PASSWORD = 'Sunrise-Clinic-2026!'
_counter = iter(range(1000, 100000))

PRO_URLS = [
    ('professionals:dashboard', []),
    ('professionals:profile', []),
    ('professionals:change-password', []),
    ('professionals:services', []),
    ('professionals:availability', []),
    ('professionals:appointments', []),
    ('professionals:notifications', []),
    ('professionals:affiliations', []),
]


def service(name):
    return HomeCareService.objects.get(name=name)


def tomorrow():
    return kampala_now().date() + timedelta(days=1)


def png_upload(name='photo.png'):
    buffer = BytesIO()
    Image.new('RGB', (8, 8), (24, 38, 56)).save(buffer, format='PNG')
    return SimpleUploadedFile(name, buffer.getvalue(), content_type='image/png')


class ProfessionalDashboardTestCase(TestCase):
    # Whether the signed-in professional gets an approved hospital affiliation
    # (needed to be bookable). The affiliation tests start without one.
    pro_affiliated = True

    def setUp(self):
        reviewer = User.objects.create_user(
            'reviewer@example.com', None, first_name='R', last_name='Viewer',
            role=User.Role.ADMINISTRATOR, is_staff=True,
        )
        reviewer.user_permissions.add(Permission.objects.get(codename='review_professionalverification'))
        self.reviewer = User.objects.get(pk=reviewer.pk)

        self.pro = self.make_professional('Akello', affiliated=self.pro_affiliated)
        self.user = self.pro.user
        self.client.force_login(self.user)
        self.patient = self.make_patient('Amina')

    # -- helpers -------------------------------------------------------------

    def make_patient(self, first_name):
        n = next(_counter)
        user = User.objects.create_user(
            f'patient{n}@example.com', PASSWORD, first_name=first_name, last_name='Nakato',
            role=User.Role.PATIENT, phone_number='+256712345678',
        )
        PatientProfile.objects.create(user=user, district='Kampala', address='Plot 4, Kira Road')
        return user

    def make_professional(self, last_name, *, verify=True, services=('Dressing changes',), slots=2,
                          affiliated=True):
        n = next(_counter)
        user = User.objects.create_user(
            f'{last_name.lower()}{n}@example.com', PASSWORD, first_name='Grace', last_name=last_name,
            role=User.Role.HEALTHCARE_PROFESSIONAL, phone_number='+256700000001',
        )
        profile = ProfessionalProfile.objects.create(
            user=user, professional_title=ProfessionalProfile.ProfessionalTitle.NURSE,
            registration_number=f'REG/{n}', professional_council=ProfessionalProfile.ProfessionalCouncil.UNMC,
            qualification='Diploma in Nursing', years_of_experience=6, district='Kampala',
            practice_type=ProfessionalProfile.PracticeType.INDEPENDENT,
        )
        for name in services:
            ProfessionalService.objects.create(professional=profile, service=service(name))
        if affiliated:
            approve_affiliation(profile)
        if verify:
            self.verify(profile)
        for i in range(slots):
            AvailabilitySlot.objects.create(
                professional=profile, date=tomorrow() + timedelta(days=i),
                start_time=time(9), end_time=time(11),
            )
        return profile

    def verify(self, profile, **extra):
        record = profile.verification_records.get(status=VerificationStatus.PENDING)
        return record.record_decision(
            status=VerificationStatus.VERIFIED, checked_by=self.reviewer,
            source_reference=f'{OFFICIAL_PORTAL_URL} - searched', notes='Checked.', **extra,
        )

    def slot(self, professional=None, index=0):
        professional = professional or self.pro
        return professional.availability_slots.order_by('date', 'start_time')[index]

    def book(self, professional=None, patient=None, index=0):
        professional = professional or self.pro
        return request_appointment(
            patient or self.patient, professional=professional,
            slot=self.slot(professional, index), service=service('Dressing changes'),
        )

    def notify(self, recipient, title, is_read=False):
        n = next(_counter)
        return Notification.objects.create(
            recipient=recipient, title=title, message=f'Message {n}',
            notification_type=NotificationType.NEW_APPOINTMENT_REQUEST,
            event_key=f'test:{n}', is_read=is_read, read_at=kampala_now() if is_read else None,
        )


# -- Access ---------------------------------------------------------------------


class AccessTests(ProfessionalDashboardTestCase):
    def test_anonymous_visitors_are_sent_to_login(self):
        self.client.logout()
        for name, args in PRO_URLS:
            url = reverse(name, args=args)
            self.assertRedirects(self.client.get(url), f"{reverse('accounts:login')}?next={url}")

    def test_patients_and_staff_are_refused(self):
        staff = User.objects.create_superuser('admin@example.com', PASSWORD, first_name='A', last_name='B')
        for user in (self.patient, staff):
            self.client.force_login(user)
            for name, args in PRO_URLS:
                self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 403, name)

    def test_every_page_loads_for_the_professional_and_is_not_cached(self):
        for name, args in PRO_URLS:
            response = self.client.get(reverse(name, args=args))
            self.assertEqual(response.status_code, 200, name)
            self.assertIn('no-store', response.headers['Cache-Control'])

    def test_actions_only_accept_post(self):
        appointment = self.book()
        for name, pk in (('professionals:accept-appointment', appointment.pk),
                         ('professionals:toggle-slot', self.slot().pk),
                         ('professionals:remove-service', service('Dressing changes').pk),
                         ('professionals:notifications-read-all', None)):
            url = reverse(name, args=[pk] if pk else [])
            self.assertEqual(self.client.get(url).status_code, 405, name)

    def test_post_forms_carry_csrf_tokens(self):
        self.book()
        for name in ('professionals:profile', 'professionals:services',
                     'professionals:availability', 'professionals:appointments'):
            self.assertContains(self.client.get(reverse(name)), 'csrfmiddlewaretoken')

    def test_professional_without_profile_is_told_to_contact_an_administrator(self):
        user = User.objects.create_user(
            'noprofile@example.com', PASSWORD, first_name='No', last_name='Profile',
            role=User.Role.HEALTHCARE_PROFESSIONAL,
        )
        self.client.force_login(user)
        self.assertContains(self.client.get(reverse('professionals:dashboard')), 'has not been set up')
        for name in ('professionals:profile', 'professionals:services', 'professionals:availability',
                     'professionals:appointments', 'professionals:affiliations'):
            self.assertRedirects(self.client.get(reverse(name)), reverse('professionals:dashboard'))


# -- Overview -----------------------------------------------------------------------


class DashboardOverviewTests(ProfessionalDashboardTestCase):
    url = reverse('professionals:dashboard')

    def test_statistics_come_from_the_database(self):
        self.book(index=0)                               # pending
        accept_appointment(self.user, self.book(index=1))  # accepted, upcoming
        other = self.make_professional('Mugisha')
        self.book(professional=other, patient=self.make_patient('Zawadi'))  # someone else's: not counted
        self.notify(self.user, 'Unread one')
        self.notify(self.user, 'Read one', is_read=True)

        response = self.client.get(self.url)
        self.assertEqual(response.context['stats'], {'pending': 1, 'accepted': 1, 'upcoming': 1})
        # Two "new request" notifications from the bookings, plus the unread one above.
        unread = Notification.objects.filter(recipient=self.user, is_read=False).count()
        self.assertEqual(unread, 3)
        self.assertEqual(response.context['unread_notifications'], unread)
        self.assertContains(response, 'Welcome, Grace')

    def test_recent_requests_and_upcoming_visits_list_only_own_appointments(self):
        pending = self.book(index=0)
        accepted = self.book(index=1, patient=self.make_patient('Brian'))
        accept_appointment(self.user, accepted)
        other_patient = self.make_patient('Zawadi')
        self.book(professional=self.make_professional('Mugisha'), patient=other_patient)

        response = self.client.get(self.url)
        self.assertEqual(response.context['recent_requests'], [pending])
        self.assertEqual(response.context['upcoming_visits'], [accepted])
        self.assertContains(response, 'Amina Nakato')
        self.assertNotContains(response, 'Zawadi')

    def test_pending_verification(self):
        self.client.force_login(self.make_professional('Opio', verify=False).user)
        response = self.client.get(self.url)
        self.assertEqual(response.context['verification'].status, 'pending')
        self.assertContains(response, 'Pending verification')
        self.assertFalse(response.context['readiness']['visible'])

    def test_verified(self):
        response = self.client.get(self.url)
        self.assertEqual(response.context['verification'].status, 'verified')
        self.assertContains(response, 'Your registration has been verified.')
        self.assertTrue(response.context['readiness']['bookable'])

    def test_rejected(self):
        profile = self.make_professional('Opio', verify=False)
        profile.verification_records.get().record_decision(
            status=VerificationStatus.REJECTED, checked_by=self.reviewer,
            source_reference='Portal', notes='Internal reviewer note',
        )
        self.client.force_login(profile.user)
        response = self.client.get(self.url)
        self.assertEqual(response.context['verification'].status, 'rejected')
        self.assertContains(response, 'Rejected')
        self.assertNotContains(response, 'Internal reviewer note')
        self.assertFalse(response.context['readiness']['visible'])

    def test_expired_and_marked_expired_with_new_check_waiting(self):
        profile = self.make_professional('Opio', verify=False)
        self.verify(profile).mark_expired()
        ProfessionalVerification.objects.create(professional=profile)  # the re-check
        self.client.force_login(profile.user)
        state = self.client.get(self.url).context['verification']
        self.assertEqual((state.status, state.recheck_pending), ('expired', True))

    def test_licence_date_passed_counts_as_expired(self):
        record = self.pro.verification_records.get(status=VerificationStatus.VERIFIED)
        # The expiry job has not run yet; the licence date has passed.
        ProfessionalVerification.objects.filter(pk=record.pk).update(licence_expiry_date=date(2020, 1, 1))
        response = self.client.get(self.url)
        self.assertEqual(response.context['verification'].status, 'expired')
        self.assertFalse(response.context['readiness']['visible'])

    def test_unverified_professional_with_services_and_slots_is_not_bookable(self):
        self.client.force_login(self.make_professional('Opio', verify=False).user)
        readiness = self.client.get(self.url).context['readiness']
        self.assertTrue(readiness['has_services'] and readiness['has_open_slots'])
        self.assertFalse(readiness['visible'] or readiness['bookable'])


# -- Profile ---------------------------------------------------------------------------


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix='easydoctor-test-media-'))
class ProfileTests(ProfessionalDashboardTestCase):
    url = reverse('professionals:profile')

    @classmethod
    def tearDownClass(cls):
        from django.conf import settings
        shutil.rmtree(settings.MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()

    def data(self, **changes):
        data = {
            'bio': 'Home nursing for older adults.', 'qualification': 'BSc Nursing',
            'years_of_experience': 8, 'district': 'Wakiso', 'address': 'Plot 9',
            'phone_number': '0772 123 456',
        }
        data.update(changes)
        return data

    def test_professional_updates_their_details(self):
        response = self.client.post(self.url, self.data())
        self.assertRedirects(response, self.url)
        self.pro.refresh_from_db()
        self.user.refresh_from_db()
        self.assertEqual((self.pro.bio, self.pro.qualification, self.pro.years_of_experience, self.pro.district),
                         ('Home nursing for older adults.', 'BSc Nursing', 8, 'Wakiso'))
        self.assertEqual(self.user.phone_number, '+256772123456')

    def test_practice_type_is_not_editable_and_existing_value_is_kept(self):
        affiliations_before = list(self.pro.hospital_affiliations.values_list('pk', 'status'))
        response = self.client.get(self.url)
        self.assertNotIn('practice_type', response.context['profile_form'].fields)
        self.assertNotContains(response, 'name="practice_type"')
        self.client.post(self.url, self.data(
            practice_type=ProfessionalProfile.PracticeType.HOSPITAL_AFFILIATED,
        ))
        self.pro.refresh_from_db()
        # The legacy value is neither changed nor deleted, and affiliations are untouched.
        self.assertEqual(self.pro.practice_type, ProfessionalProfile.PracticeType.INDEPENDENT)
        self.assertEqual(list(self.pro.hospital_affiliations.values_list('pk', 'status')), affiliations_before)

    def test_registration_details_and_role_cannot_be_changed(self):
        before = (self.pro.registration_number, self.pro.professional_council, self.pro.professional_title)
        self.client.post(self.url, self.data(
            registration_number='FAKE/1', professional_council='umdpc', professional_title='doctor',
            first_name='Changed', role=User.Role.ADMINISTRATOR, is_staff='on',
        ))
        self.pro.refresh_from_db()
        self.user.refresh_from_db()
        self.assertEqual((self.pro.registration_number, self.pro.professional_council,
                          self.pro.professional_title), before)
        self.assertEqual((self.user.first_name, self.user.role, self.user.is_staff),
                         ('Grace', User.Role.HEALTHCARE_PROFESSIONAL, False))
        self.assertTrue(is_professional_verified(self.pro))  # still verified, nothing re-opened
        self.assertFalse(self.pro.verification_records.filter(status=VerificationStatus.PENDING).exists())

    def test_invalid_input_is_reported(self):
        response = self.client.post(self.url, self.data(years_of_experience=99, phone_number='12'))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['profile_form'].errors.get('years_of_experience'))
        self.assertTrue(response.context['contact_form'].errors.get('phone_number'))

    def test_profile_photo_upload_and_removal(self):
        self.client.post(self.url, self.data(profile_picture=png_upload()))
        self.pro.refresh_from_db()
        self.assertTrue(self.pro.profile_picture.name.startswith('professionals/profile_pictures/'))

        self.client.post(self.url, self.data(remove_profile_picture='on'))
        self.pro.refresh_from_db()
        self.assertFalse(self.pro.profile_picture)

    def test_a_file_that_is_not_an_image_is_refused(self):
        fake = SimpleUploadedFile('photo.png', b'not an image', content_type='image/png')
        response = self.client.post(self.url, self.data(profile_picture=fake))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['profile_form'].errors.get('profile_picture'))
        self.pro.refresh_from_db()
        self.assertFalse(self.pro.profile_picture)

    def test_registration_information_is_shown_read_only(self):
        response = self.client.get(self.url)
        self.assertContains(response, self.pro.registration_number)
        self.assertNotIn('registration_number', response.context['profile_form'].fields)

    def test_change_password(self):
        response = self.client.post(reverse('professionals:change-password'), {
            'old_password': PASSWORD, 'new_password1': 'Another-Strong-Pass-42',
            'new_password2': 'Another-Strong-Pass-42',
        })
        self.assertRedirects(response, self.url)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('Another-Strong-Pass-42'))
        self.assertEqual(self.client.get(self.url).status_code, 200)  # still signed in


# -- Services ----------------------------------------------------------------------------


class ServicesTests(ProfessionalDashboardTestCase):
    url = reverse('professionals:services')

    def offered(self):
        return set(ProfessionalService.objects.filter(professional=self.pro).values_list('service__name', flat=True))

    def test_page_lists_the_catalogue_by_category(self):
        response = self.client.get(self.url)
        self.assertEqual(len(response.context['categories']), 9)
        self.assertContains(response, 'Wound Care')
        self.assertContains(response, 'Diabetes monitoring')

    def test_select_and_remove_services(self):
        ids = [service('Diabetes monitoring').pk, service('Wound cleaning').pk]
        self.assertRedirects(self.client.post(self.url, {'services': ids}), self.url)
        self.assertEqual(self.offered(), {'Diabetes monitoring', 'Wound cleaning'})  # Dressing changes removed

    def test_remove_one_service(self):
        pk = service('Dressing changes').pk
        self.assertRedirects(self.client.post(reverse('professionals:remove-service', args=[pk])), self.url)
        self.assertEqual(self.offered(), set())

    def test_removing_a_service_not_offered_is_not_found(self):
        pk = service('Wound cleaning').pk
        self.assertEqual(self.client.post(reverse('professionals:remove-service', args=[pk])).status_code, 404)

    def test_inactive_services_cannot_be_selected(self):
        inactive = service('Wound cleaning')
        HomeCareService.objects.filter(pk=inactive.pk).update(is_active=False)
        response = self.client.post(self.url, {'services': [inactive.pk]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.offered(), {'Dressing changes'})

    def test_existing_appointments_are_kept_when_a_service_is_removed(self):
        appointment = self.book()
        self.client.post(self.url, {'services': []})
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, AppointmentStatus.PENDING)


# -- Availability ---------------------------------------------------------------------------


class AvailabilityTests(ProfessionalDashboardTestCase):
    url = reverse('professionals:availability')

    def add(self, day, start, end):
        return self.client.post(self.url, {'date': day.isoformat(), 'start_time': start, 'end_time': end})

    def test_add_a_slot(self):
        day = tomorrow() + timedelta(days=10)
        self.assertRedirects(self.add(day, '14:00', '16:00'), self.url)
        slot = AvailabilitySlot.objects.get(professional=self.pro, date=day)
        self.assertEqual((slot.start_time, slot.end_time, slot.is_available), (time(14), time(16), True))

    def test_end_must_be_after_start(self):
        response = self.add(tomorrow() + timedelta(days=10), '16:00', '14:00')
        self.assertTrue(response.context['form'].errors.get('end_time'))

    def test_past_dates_are_refused(self):
        response = self.add(kampala_now().date() - timedelta(days=1), '09:00', '10:00')
        self.assertTrue(response.context['form'].errors.get('date'))

    def test_overlapping_slots_are_refused(self):
        response = self.add(tomorrow(), '10:00', '12:00')  # overlaps 09:00-11:00
        self.assertTrue(response.context['form'].errors.get('start_time'))
        self.assertEqual(AvailabilitySlot.objects.filter(professional=self.pro, date=tomorrow()).count(), 1)

    def test_edit_a_slot(self):
        slot = self.slot()
        response = self.client.post(reverse('professionals:edit-slot', args=[slot.pk]), {
            'date': slot.date.isoformat(), 'start_time': '13:00', 'end_time': '15:00', 'is_available': 'on',
        })
        self.assertRedirects(response, self.url)
        slot.refresh_from_db()
        self.assertEqual((slot.start_time, slot.end_time), (time(13), time(15)))

    def test_booked_slot_keeps_its_time(self):
        self.book()
        slot = self.slot()
        self.client.post(reverse('professionals:edit-slot', args=[slot.pk]), {
            'date': slot.date.isoformat(), 'start_time': '13:00', 'end_time': '15:00',
        })
        slot.refresh_from_db()
        self.assertEqual((slot.start_time, slot.is_available), (time(9), False))

    def test_mark_unavailable_and_available_again(self):
        slot = self.slot()
        toggle = reverse('professionals:toggle-slot', args=[slot.pk])
        self.client.post(toggle)
        slot.refresh_from_db()
        self.assertFalse(slot.is_available)
        self.client.post(toggle)
        slot.refresh_from_db()
        self.assertTrue(slot.is_available)

    def test_remove_a_slot_without_appointments(self):
        slot = self.slot()
        self.client.post(reverse('professionals:remove-slot', args=[slot.pk]))
        self.assertFalse(AvailabilitySlot.objects.filter(pk=slot.pk).exists())

    def test_slots_with_appointment_history_are_never_deleted(self):
        appointment = self.book()
        from appointments.services import reject_appointment
        reject_appointment(self.user, appointment)  # history, slot no longer held
        slot = self.slot()
        response = self.client.post(reverse('professionals:remove-slot', args=[slot.pk]), follow=True)
        self.assertTrue(AvailabilitySlot.objects.filter(pk=slot.pk).exists())
        self.assertContains(response, 'kept as part of their history')
        history = self.client.get(self.url, {'show': 'history'})
        self.assertEqual(list(history.context['page'].object_list), [slot])

    def test_cannot_manage_another_professionals_slots(self):
        other_slot = self.slot(self.make_professional('Mugisha'))
        for name in ('professionals:edit-slot', 'professionals:toggle-slot', 'professionals:remove-slot'):
            self.assertEqual(self.client.post(reverse(name, args=[other_slot.pk])).status_code, 404, name)
        other_slot.refresh_from_db()
        self.assertTrue(other_slot.is_available)


# -- Appointments ---------------------------------------------------------------------------


class AppointmentTests(ProfessionalDashboardTestCase):
    url = reverse('professionals:appointments')

    def action(self, name, appointment, **data):
        return self.client.post(reverse(name, args=[appointment.pk]), data)

    def status_of(self, appointment):
        appointment.refresh_from_db()
        return appointment.status

    def test_lists_appointments_by_status_with_patient_details(self):
        appointment = self.book()
        response = self.client.get(self.url, {'status': 'pending'})
        self.assertEqual(response.context['appointments'], [appointment])
        for text in ('Amina Nakato', 'Dressing changes', 'Plot 4, Kira Road', '+256712345678'):
            self.assertContains(response, text)
        self.assertNotContains(response, self.patient.email)

    def test_contact_number_is_hidden_once_closed(self):
        self.action('professionals:reject-appointment', self.book())
        response = self.client.get(self.url, {'status': 'rejected'})
        self.assertContains(response, 'Amina Nakato')
        self.assertNotContains(response, '+256712345678')

    def test_accept_notifies_the_patient(self):
        appointment = self.book()
        self.assertRedirects(self.action('professionals:accept-appointment', appointment), self.url)
        self.assertEqual(self.status_of(appointment), AppointmentStatus.ACCEPTED)
        self.assertTrue(Notification.objects.filter(
            recipient=self.patient, notification_type=NotificationType.APPOINTMENT_ACCEPTED).exists())

    def test_unverified_professional_cannot_accept(self):
        appointment = self.book()
        ProfessionalVerification.objects.filter(professional=self.pro).update(licence_expiry_date=date(2020, 1, 1))
        response = self.client.post(reverse('professionals:accept-appointment', args=[appointment.pk]), follow=True)
        self.assertEqual(self.status_of(appointment), AppointmentStatus.PENDING)
        self.assertContains(response, 'verification is not current')

    def test_reject(self):
        appointment = self.book()
        self.action('professionals:reject-appointment', appointment)
        self.assertEqual(self.status_of(appointment), AppointmentStatus.REJECTED)

    def test_cancel_requires_a_reason(self):
        appointment = self.book()
        accept_appointment(self.user, appointment)
        response = self.client.post(
            reverse('professionals:cancel-appointment', args=[appointment.pk]), {'reason': '  '}, follow=True,
        )
        self.assertEqual(self.status_of(appointment), AppointmentStatus.ACCEPTED)
        self.assertContains(response, 'Give a reason')

        self.action('professionals:cancel-appointment', appointment, reason='Called away to an emergency.')
        appointment.refresh_from_db()
        self.assertEqual((appointment.status, appointment.cancelled_by, appointment.cancellation_reason),
                         (AppointmentStatus.CANCELLED, CancelledBy.PROFESSIONAL, 'Called away to an emergency.'))

    def test_pending_requests_are_declined_not_cancelled(self):
        appointment = self.book()
        self.action('professionals:cancel-appointment', appointment, reason='Busy')
        self.assertEqual(self.status_of(appointment), AppointmentStatus.PENDING)

    def test_complete_only_once_the_visit_has_started(self):
        appointment = self.book()
        accept_appointment(self.user, appointment)
        response = self.client.post(
            reverse('professionals:complete-appointment', args=[appointment.pk]), follow=True,
        )
        self.assertEqual(self.status_of(appointment), AppointmentStatus.ACCEPTED)
        self.assertContains(response, 'once its visit time has started')

        later = appointment.start_datetime + timedelta(minutes=30)
        with mock.patch('appointments.models.kampala_now', return_value=later):
            self.action('professionals:complete-appointment', appointment)
        self.assertEqual(self.status_of(appointment), AppointmentStatus.COMPLETED)

    def test_another_professionals_appointment_is_not_found(self):
        appointment = self.book(professional=self.make_professional('Mugisha'))
        for name in ('professionals:accept-appointment', 'professionals:reject-appointment',
                     'professionals:complete-appointment', 'professionals:cancel-appointment'):
            self.assertEqual(self.action(name, appointment, reason='x').status_code, 404, name)
        self.assertEqual(self.status_of(appointment), AppointmentStatus.PENDING)

    def test_redirect_goes_back_only_to_own_pages(self):
        appointment = self.book()
        response = self.action('professionals:reject-appointment', appointment, next='https://evil.example/')
        self.assertRedirects(response, self.url)
        appointment = self.book(index=1)
        response = self.action('professionals:reject-appointment', appointment,
                               next=reverse('professionals:dashboard'))
        self.assertRedirects(response, reverse('professionals:dashboard'))


# -- Notifications -----------------------------------------------------------------------------


class NotificationTests(ProfessionalDashboardTestCase):
    url = reverse('professionals:notifications')

    def test_list_distinguishes_read_and_unread(self):
        self.notify(self.user, 'New request')
        self.notify(self.user, 'Old update', is_read=True)
        response = self.client.get(self.url)
        self.assertContains(response, 'Unread: </span>New request', html=False)
        unread = self.client.get(self.url, {'show': 'unread'})
        self.assertEqual([n.title for n in unread.context['page']], ['New request'])

    def test_booking_creates_a_notification_for_the_professional(self):
        self.book()
        response = self.client.get(self.url)
        self.assertEqual(response.context['unread_notifications'], 1)
        self.assertContains(response, 'View appointment')

    def test_mark_one_and_all_as_read(self):
        first = self.notify(self.user, 'One')
        self.notify(self.user, 'Two')
        self.client.post(reverse('professionals:notification-read', args=[first.pk]))
        first.refresh_from_db()
        self.assertTrue(first.is_read)
        self.client.post(reverse('professionals:notifications-read-all'))
        self.assertFalse(Notification.objects.filter(recipient=self.user, is_read=False).exists())

    def test_another_users_notification_is_not_found(self):
        theirs = self.notify(self.patient, 'Not yours')
        response = self.client.post(reverse('professionals:notification-read', args=[theirs.pk]))
        self.assertEqual(response.status_code, 404)
        theirs.refresh_from_db()
        self.assertFalse(theirs.is_read)


# -- Hospital affiliations ------------------------------------------------------------------------


class AffiliationTests(ProfessionalDashboardTestCase):
    url = reverse('professionals:affiliations')
    pro_affiliated = False

    def test_affiliations_are_shown_with_their_status(self):
        hospital = Hospital.objects.create(
            name='Mengo Hospital', facility_type=Hospital.FacilityType.GENERAL_HOSPITAL,
            email='info@example-hospital.ug', phone_number='+256414123456',
            district='Kampala', address='Mengo Hill Road',
        )
        HospitalAffiliation.objects.create(
            hospital=hospital, professional=self.pro, position='Ward Nurse', start_date=date(2023, 3, 1),
        )
        response = self.client.get(self.url)
        for text in ('Mengo Hospital', 'Ward Nurse', 'Pending', '1 March 2023'):
            self.assertContains(response, text)

    def test_professional_cannot_approve_their_own_affiliation(self):
        hospital = Hospital.objects.create(
            name='Nsambya Hospital', facility_type=Hospital.FacilityType.GENERAL_HOSPITAL,
            email='info@example-nsambya.ug', phone_number='+256414123457',
            district='Kampala', address='Nsambya Road',
        )
        affiliation = HospitalAffiliation.objects.create(
            hospital=hospital, professional=self.pro, position='Nurse', start_date=date(2023, 3, 1),
        )
        self.client.post(self.url, {'status': 'approved'})
        affiliation.refresh_from_db()
        self.assertEqual(affiliation.status, 'pending')

    def test_professional_without_affiliations(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'You have no hospital affiliations')
        # Having no affiliation is not presented as an eligible alternative.
        self.assertNotContains(response, 'independent')
        self.assertContains(response, 'at least one affiliation with an approved hospital')

    def test_other_professionals_affiliations_are_not_shown(self):
        hospital = Hospital.objects.create(
            name='Kibuli Hospital', facility_type=Hospital.FacilityType.GENERAL_HOSPITAL,
            email='info@example-kibuli.ug', phone_number='+256414123458',
            district='Kampala', address='Kibuli Road',
        )
        HospitalAffiliation.objects.create(
            hospital=hospital, professional=self.make_professional('Mugisha'),
            position='Nurse', start_date=date(2023, 3, 1),
        )
        self.assertNotContains(self.client.get(self.url), 'Kibuli Hospital')


class AffiliationRequestTests(ProfessionalDashboardTestCase):
    """Professionals request affiliations; only administrators decide them."""

    url = reverse('professionals:affiliations')
    pro_affiliated = False

    def setUp(self):
        super().setUp()
        self.mengo = self.make_hospital('Mengo Hospital')
        self.nsambya = self.make_hospital('Nsambya Hospital')

    def make_hospital(self, name, status=ApprovalStatus.APPROVED):
        n = next(_counter)
        return Hospital.objects.create(
            name=name, facility_type=Hospital.FacilityType.GENERAL_HOSPITAL,
            email=f'info{n}@example-hospital.ug', phone_number='+256414123456',
            district='Kampala', address=f'{name} Road', status=status,
        )

    def request(self, client=None, **changes):
        data = {'hospital': self.mengo.pk, 'position': 'Ward Nurse', 'department': 'Surgery',
                'start_date': '2023-03-01'}
        data.update(changes)
        return (client or self.client).post(self.url, data)

    def make_admin(self):
        admin = User.objects.create_superuser('admin@example.com', PASSWORD, first_name='Ada', last_name='Admin')
        return admin

    # -- the request form -----------------------------------------------------

    def test_form_offers_only_approved_hospitals(self):
        self.make_hospital('Pending Clinic', ApprovalStatus.PENDING)
        self.make_hospital('Rejected Clinic', ApprovalStatus.REJECTED)
        response = self.client.get(self.url)
        self.assertEqual(
            {h.name for h in response.context['form'].fields['hospital'].queryset},
            {'Mengo Hospital', 'Nsambya Hospital'},
        )
        self.assertContains(response, 'name="hospital"')
        self.assertNotContains(response, 'Pending Clinic')
        self.assertNotContains(response, 'Rejected Clinic')
        self.assertNotContains(response, 'name="status"')
        self.assertNotContains(response, 'name="professional"')

    def test_request_creates_a_pending_affiliation(self):
        response = self.request()
        self.assertRedirects(response, self.url)
        affiliation = HospitalAffiliation.objects.get()
        self.assertEqual(
            (affiliation.professional, affiliation.hospital, affiliation.position,
             affiliation.department, affiliation.start_date, affiliation.status),
            (self.pro, self.mengo, 'Ward Nurse', 'Surgery', date(2023, 3, 1), ApprovalStatus.PENDING),
        )
        page = self.client.get(self.url)
        self.assertContains(page, 'Waiting for review by EasyDoctor.')

    def test_department_is_optional(self):
        self.request(department='')
        self.assertEqual(HospitalAffiliation.objects.get().department, '')

    def test_position_hospital_and_start_date_are_required(self):
        response = self.request(hospital='', position='', start_date='')
        self.assertEqual(response.status_code, 200)
        for field in ('hospital', 'position', 'start_date'):
            self.assertIn(field, response.context['form'].errors)
        self.assertFalse(HospitalAffiliation.objects.exists())

    def test_start_date_cannot_be_in_the_future(self):
        response = self.request(start_date=(kampala_now().date() + timedelta(days=3)).isoformat())
        self.assertIn('start_date', response.context['form'].errors)
        self.assertFalse(HospitalAffiliation.objects.exists())

    def test_unapproved_hospitals_cannot_be_requested(self):
        for status in (ApprovalStatus.PENDING, ApprovalStatus.REJECTED):
            hospital = self.make_hospital(f'{status} Clinic', status)
            response = self.request(hospital=hospital.pk)
            self.assertIn('hospital', response.context['form'].errors)
        self.assertFalse(HospitalAffiliation.objects.exists())

    def test_status_and_professional_cannot_be_chosen(self):
        other = self.make_professional('Mugisha', affiliated=False)
        self.request(status=ApprovalStatus.APPROVED, professional=other.pk, professional_id=other.pk)
        affiliation = HospitalAffiliation.objects.get()
        self.assertEqual(affiliation.professional, self.pro)
        self.assertEqual(affiliation.status, ApprovalStatus.PENDING)
        self.assertFalse(other.hospital_affiliations.exists())

    # -- duplicates and reapplying --------------------------------------------

    def test_duplicate_pending_request_is_refused(self):
        self.request()
        response = self.request(position='Senior Nurse')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'You already have a pending affiliation request with this hospital.')
        self.assertEqual(HospitalAffiliation.objects.count(), 1)
        # A different hospital is a separate request.
        self.request(hospital=self.nsambya.pk)
        self.assertEqual(HospitalAffiliation.objects.count(), 2)

    def test_approved_affiliation_cannot_be_requested_again(self):
        HospitalAffiliation.objects.create(
            hospital=self.mengo, professional=self.pro, position='Nurse',
            start_date=date(2022, 1, 1), status=ApprovalStatus.APPROVED,
        )
        response = self.request()
        self.assertContains(response, 'You already have an approved affiliation with this hospital.')
        self.assertEqual(HospitalAffiliation.objects.count(), 1)

    def test_professional_can_apply_again_after_rejection(self):
        rejected = HospitalAffiliation.objects.create(
            hospital=self.mengo, professional=self.pro, position='Nurse',
            start_date=date(2022, 1, 1), status=ApprovalStatus.REJECTED,
        )
        self.assertContains(self.client.get(self.url), 'You can send a new request for this hospital.')
        self.assertRedirects(self.request(), self.url)
        self.assertEqual(
            sorted(self.pro.hospital_affiliations.values_list('status', flat=True)),
            [ApprovalStatus.PENDING, ApprovalStatus.REJECTED],
        )
        rejected.refresh_from_db()
        self.assertEqual(rejected.status, ApprovalStatus.REJECTED)  # history is kept
        # ...but only one new pending request at a time.
        self.request()
        self.assertEqual(self.pro.hospital_affiliations.filter(status=ApprovalStatus.PENDING).count(), 1)

    # -- access -----------------------------------------------------------------

    def test_other_roles_and_visitors_cannot_request(self):
        self.client.logout()
        response = self.request()
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('accounts:login'), response['Location'])
        self.client.force_login(self.patient)
        self.assertEqual(self.request().status_code, 403)
        self.assertFalse(HospitalAffiliation.objects.exists())

    def test_professional_cannot_approve_or_reject_their_own_request(self):
        self.request()
        affiliation = HospitalAffiliation.objects.get()
        review = reverse('administration:affiliation-review', args=[affiliation.pk])
        for action in ('approve', 'reject'):
            response = self.client.post(review, {'action': action})
            self.assertIn(response.status_code, (302, 403))
            affiliation.refresh_from_db()
            self.assertEqual(affiliation.status, ApprovalStatus.PENDING)
        # The Django admin is closed to them too.
        admin_url = reverse('admin:hospitals_hospitalaffiliation_change', args=[affiliation.pk])
        self.client.post(admin_url, {'status': ApprovalStatus.APPROVED})
        affiliation.refresh_from_db()
        self.assertEqual(affiliation.status, ApprovalStatus.PENDING)
        self.assertFalse(LogEntry.objects.exists())

    # -- administrator decisions ------------------------------------------------

    def test_administrator_approval_is_logged_and_makes_the_affiliation_count(self):
        from professionals.eligibility import check_eligibility

        self.request()
        affiliation = HospitalAffiliation.objects.get()
        self.assertFalse(check_eligibility(self.pro).affiliated)
        admin = self.make_admin()
        self.client.force_login(admin)
        self.client.post(reverse('administration:affiliation-review', args=[affiliation.pk]), {'action': 'approve'})
        affiliation.refresh_from_db()
        self.assertEqual(affiliation.status, ApprovalStatus.APPROVED)
        entry = LogEntry.objects.get(object_id=str(affiliation.pk))
        self.assertEqual((entry.user, entry.change_message), (admin, 'Approved affiliation request.'))
        eligibility = check_eligibility(self.pro)
        self.assertTrue(eligibility.affiliated)
        self.assertTrue(eligibility.eligible)

    def test_administrator_rejection_is_logged_and_professional_may_reapply(self):
        self.request()
        affiliation = HospitalAffiliation.objects.get()
        admin = self.make_admin()
        self.client.force_login(admin)
        self.client.post(reverse('administration:affiliation-review', args=[affiliation.pk]), {'action': 'reject'})
        affiliation.refresh_from_db()
        self.assertEqual(affiliation.status, ApprovalStatus.REJECTED)
        self.assertEqual(LogEntry.objects.get(object_id=str(affiliation.pk)).change_message,
                         'Rejected affiliation request.')
        self.client.force_login(self.user)
        self.assertRedirects(self.request(), self.url)
        self.assertEqual(HospitalAffiliation.objects.filter(status=ApprovalStatus.PENDING).count(), 1)

    def test_administrator_without_review_permission_cannot_decide(self):
        self.request()
        affiliation = HospitalAffiliation.objects.get()
        viewer = User.objects.create_user(
            'viewer@example.com', PASSWORD, first_name='V', last_name='Iewer',
            role=User.Role.ADMINISTRATOR, is_staff=True,
        )
        viewer.user_permissions.add(Permission.objects.get(codename='view_hospitalaffiliation'))
        self.client.force_login(viewer)
        response = self.client.post(
            reverse('administration:affiliation-review', args=[affiliation.pk]), {'action': 'approve'},
        )
        self.assertEqual(response.status_code, 403)
        affiliation.refresh_from_db()
        self.assertEqual(affiliation.status, ApprovalStatus.PENDING)
