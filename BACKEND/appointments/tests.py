import threading
from datetime import datetime, time, timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, TransactionTestCase, tag
from django.urls import reverse

from availability import services as availability_services
from availability.models import KAMPALA, AvailabilitySlot, kampala_now
from discovery.search import search_professionals
from hospitals.testing import approve_affiliation
from patients.models import PatientProfile
from professionals.models import ProfessionalProfile
from services.models import HomeCareService, ProfessionalService
from verification.models import OFFICIAL_PORTAL_URL, VerificationStatus

from . import services as appts
from .models import Appointment, AppointmentStatus as Status, CancelledBy

User = get_user_model()

# All users, profiles, slots and appointments exist only in the temporary
# test database. Users have no password (hashing is slow).


def make_user(email, role, **extra):
    extra.setdefault('first_name', 'Test')
    extra.setdefault('last_name', 'User')
    return User.objects.create_user(email, None, role=role, **extra)


def make_patient(email='patient@example.com'):
    user = make_user(email, User.Role.PATIENT, phone_number='+256700111222')
    PatientProfile.objects.create(user=user, district='Kampala', address='Plot 14, Kigoowa Road')
    return User.objects.get(pk=user.pk)


def make_reviewer():
    user = make_user('reviewer@example.com', User.Role.ADMINISTRATOR, is_staff=True)
    user.user_permissions.add(Permission.objects.get(codename='review_professionalverification'))
    return User.objects.get(pk=user.pk)


def make_professional(email, reg_no, reviewer=None, services=('Dressing changes',), affiliated=True):
    """affiliated: give them an approved hospital affiliation (needed to be bookable)."""
    user = make_user(email, User.Role.HEALTHCARE_PROFESSIONAL)
    profile = ProfessionalProfile.objects.create(
        user=user, professional_title=ProfessionalProfile.ProfessionalTitle.NURSE,
        registration_number=reg_no, professional_council=ProfessionalProfile.ProfessionalCouncil.UNMC,
        qualification='Diploma in Nursing', years_of_experience=5, district='Kampala',
        practice_type=ProfessionalProfile.PracticeType.INDEPENDENT,
    )
    for name in services:
        ProfessionalService.objects.create(professional=profile, service=service(name))
    if reviewer:
        profile.verification_records.get(status=VerificationStatus.PENDING).record_decision(
            status=VerificationStatus.VERIFIED, checked_by=reviewer,
            source_reference=f'{OFFICIAL_PORTAL_URL} - searched by registration number',
        )
    if affiliated:
        approve_affiliation(profile)
    return ProfessionalProfile.objects.select_related('user').get(pk=profile.pk)


def service(name):
    return HomeCareService.objects.get(name=name)


def tomorrow():
    return kampala_now().date() + timedelta(days=1)


def make_slot(professional, day=None, start=9, end=10, **extra):
    return AvailabilitySlot.objects.create(
        professional=professional, date=day or tomorrow(),
        start_time=time(start), end_time=time(end), **extra,
    )


def at_kampala(moment_date, hour, minute=0):
    moment = datetime.combine(moment_date, time(hour, minute), tzinfo=KAMPALA)
    return mock.patch('django.utils.timezone.now', return_value=moment)


class BookingTestCase(TestCase):
    def setUp(self):
        self.reviewer = make_reviewer()
        self.patient = make_patient()
        self.pro = make_professional('nurse@example.com', 'RN/1001', self.reviewer)
        self.slot = make_slot(self.pro)
        self.dressing = service('Dressing changes')

    def book(self, user=None, slot=None, professional=None, svc=None, **extra):
        return appts.request_appointment(
            user or self.patient, professional=professional or self.pro,
            slot=slot or self.slot, service=svc or self.dressing, **extra,
        )


class RequestTests(BookingTestCase):
    def test_successful_request(self):
        appt = self.book(notes='  Please call when near.  ')
        appt.refresh_from_db()
        self.assertEqual(appt.status, Status.PENDING)
        self.assertEqual(appt.patient, self.patient.patient_profile)
        self.assertEqual(appt.professional, self.pro)
        self.assertEqual((appt.date, appt.start_time, appt.end_time),
                         (self.slot.date, time(9), time(10)))
        # Visit details default to the patient's profile and account.
        self.assertEqual(appt.address, 'Plot 14, Kigoowa Road')
        self.assertEqual(appt.district, 'Kampala')
        self.assertEqual(appt.contact_number, '+256700111222')
        self.assertEqual(appt.notes, 'Please call when near.')
        self.assertEqual(appt.start_datetime.utcoffset(), timedelta(hours=3))

    def test_visit_details_can_differ_from_profile(self):
        appt = self.book(address="Mother's home, Plot 3", district='Wakiso',
                         contact_number='+256 772 000 111')
        self.assertEqual((appt.address, appt.district, appt.contact_number),
                         ("Mother's home, Plot 3", 'Wakiso', '+256772000111'))

    def test_visit_details_required(self):
        profile = self.patient.patient_profile
        PatientProfile.objects.filter(pk=profile.pk).update(address='')
        User.objects.filter(pk=self.patient.pk).update(phone_number='')
        patient = User.objects.get(pk=self.patient.pk)
        with self.assertRaises(ValidationError) as ctx:
            self.book(user=patient)
        self.assertIn('address', ctx.exception.message_dict)
        self.assertIn('contact_number', ctx.exception.message_dict)

    def test_only_patients_can_request(self):
        other_pro = make_professional('other@example.com', 'RN/2002', self.reviewer)
        for user in (other_pro.user, self.reviewer, make_user('x@example.com', User.Role.PATIENT)):
            with self.subTest(user=user.email), self.assertRaises(PermissionDenied):
                self.book(user=user)  # the last user has no patient profile
        inactive = make_patient('inactive@example.com')
        inactive.is_active = False
        inactive.save()
        with self.assertRaises(PermissionDenied):
            self.book(user=inactive)
        self.assertFalse(Appointment.objects.exists())

    def test_unavailable_slot(self):
        self.slot.is_available = False
        self.slot.save()
        with self.assertRaisesMessage(ValidationError, 'not available'):
            self.book()

    def test_past_slot(self):
        with at_kampala(tomorrow(), 9, 30):  # the slot started at 09:00
            with self.assertRaisesMessage(ValidationError, 'already started or passed'):
                self.book()
        with at_kampala(tomorrow() + timedelta(days=1), 8):
            with self.assertRaisesMessage(ValidationError, 'already started or passed'):
                self.book()

    def test_service_not_offered(self):
        with self.assertRaisesMessage(ValidationError, 'does not offer this service'):
            self.book(svc=service('Diabetes monitoring'))

    def test_service_deactivated_in_catalogue(self):
        self.dressing.is_active = False
        self.dressing.save()
        with self.assertRaisesMessage(ValidationError, 'does not offer this service'):
            self.book()

    def test_unverified_professional(self):
        pending = make_professional('pending@example.com', 'RN/3003')  # not verified
        slot = make_slot(pending)
        with self.assertRaisesMessage(ValidationError, 'not currently verified'):
            self.book(professional=pending, slot=slot)

    def test_expired_licence(self):
        pro = make_professional('lapsing@example.com', 'RN/4004')
        pro.verification_records.get(status=VerificationStatus.PENDING).record_decision(
            status=VerificationStatus.VERIFIED, checked_by=self.reviewer,
            source_reference=OFFICIAL_PORTAL_URL, licence_expiry_date=tomorrow(),
        )
        slot = make_slot(pro, day=tomorrow() + timedelta(days=3))
        with mock.patch('django.utils.timezone.localdate', return_value=tomorrow() + timedelta(days=1)):
            with self.assertRaisesMessage(ValidationError, 'not currently verified'):
                self.book(professional=pro, slot=slot)

    def test_slot_of_another_professional(self):
        other = make_professional('other@example.com', 'RN/2002', self.reviewer)
        with self.assertRaisesMessage(ValidationError, 'belongs to another professional'):
            self.book(professional=other, slot=self.slot)


class DoubleBookingTests(BookingTestCase):
    def test_slot_cannot_be_booked_twice(self):
        self.book()
        other = make_patient('other@example.com')
        with self.assertRaisesMessage(ValidationError, 'already been booked'):
            self.book(user=other)
        with self.assertRaisesMessage(ValidationError, 'already been booked'):
            self.book()  # same patient again
        self.assertEqual(Appointment.objects.count(), 1)

    def test_database_blocks_double_booking(self):
        first = self.book()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Appointment.objects.bulk_create([Appointment(
                patient=make_patient('other@example.com').patient_profile, professional=self.pro,
                service=self.dressing, slot=self.slot, date=first.date,
                start_time=first.start_time, end_time=first.end_time,
                address='x', district='Kampala', contact_number='+256700000000',
            )])

    def test_patient_cannot_book_overlapping_visits(self):
        self.book()
        other_pro = make_professional('other@example.com', 'RN/2002', self.reviewer)
        clash = make_slot(other_pro, start=9, end=10)
        with self.assertRaisesMessage(ValidationError, 'already have an appointment at this time'):
            self.book(professional=other_pro, slot=clash)
        later = make_slot(other_pro, start=10, end=11)  # back to back is fine
        self.book(professional=other_pro, slot=later)

    def test_booked_slot_hidden_from_patients(self):
        self.assertTrue(self.slot.is_bookable)
        self.assertEqual(list(search_professionals(available=True)), [self.pro])
        self.book()
        self.assertFalse(self.slot.is_bookable)
        self.assertFalse(availability_services.bookable_slots().exists())
        self.assertEqual(list(search_professionals(available=True)), [])


class ProfessionalActionTests(BookingTestCase):
    def setUp(self):
        super().setUp()
        self.appt = self.book()
        self.pro_user = self.pro.user

    def test_view_requests(self):
        self.assertEqual(list(appts.professional_appointments(self.pro_user, 'pending')), [self.appt])
        self.assertEqual(appts.get_appointment(self.pro_user, self.appt.pk), self.appt)

    def test_accept_then_complete(self):
        appts.accept_appointment(self.pro_user, self.appt)
        self.assertEqual(list(appts.professional_appointments(self.pro_user, Status.ACCEPTED)), [self.appt])
        self.assertTrue(self.slot.is_booked)
        with self.assertRaisesMessage(ValidationError, 'once its visit time has started'):
            appts.complete_appointment(self.pro_user, self.appt)
        with at_kampala(tomorrow(), 10, 15):
            appts.complete_appointment(self.pro_user, self.appt)
        self.assertEqual(Appointment.objects.get(pk=self.appt.pk).status, Status.COMPLETED)
        # A completed visit still keeps the slot from being booked again.
        self.assertFalse(AvailabilitySlot.objects.open().filter(pk=self.slot.pk).exists())

    def test_reject_frees_the_slot(self):
        appts.reject_appointment(self.pro_user, self.appt)
        self.assertEqual(Appointment.objects.get(pk=self.appt.pk).status, Status.REJECTED)
        self.slot.refresh_from_db()
        self.assertTrue(self.slot.is_available)
        self.assertTrue(self.slot.is_bookable)
        # Another patient can now book it.
        second = self.book(user=make_patient('other@example.com'))
        self.assertEqual(second.slot, self.slot)

    def test_invalid_transitions(self):
        appts.reject_appointment(self.pro_user, self.appt)
        for action in (appts.accept_appointment, appts.complete_appointment, appts.reject_appointment):
            with self.subTest(action=action.__name__), self.assertRaises(ValidationError):
                action(self.pro_user, self.appt)
        with self.assertRaises(ValidationError):
            appts.complete_appointment(self.pro_user, self.book(user=make_patient('b@example.com')))

    def test_cannot_accept_after_start_time(self):
        with at_kampala(tomorrow(), 9, 5):
            with self.assertRaisesMessage(ValidationError, 'can no longer be accepted'):
                appts.accept_appointment(self.pro_user, self.appt)

    def test_cannot_accept_when_verification_lapsed(self):
        self.pro.verification_records.get(status=VerificationStatus.VERIFIED).mark_expired()
        with self.assertRaisesMessage(ValidationError, 'verification is not current'):
            appts.accept_appointment(self.pro_user, self.appt)


class PatientActionTests(BookingTestCase):
    def test_view_own_appointments_and_details(self):
        appt = self.book()
        self.assertEqual(list(appts.patient_appointments(self.patient)), [appt])
        detail = appts.get_appointment(self.patient, appt.pk)
        self.assertEqual((detail.status, detail.service, detail.professional),
                         (Status.PENDING, self.dressing, self.pro))

    def test_cancel_pending_frees_slot(self):
        appt = self.book()
        appts.cancel_appointment(self.patient, appt)
        self.assertEqual(Appointment.objects.get(pk=appt.pk).status, Status.CANCELLED)
        self.assertTrue(self.slot.is_bookable)
        self.assertTrue(AvailabilitySlot.objects.filter(pk=self.slot.pk).exists())  # never deleted

    def test_cancel_accepted_frees_slot(self):
        appt = self.book()
        appts.accept_appointment(self.pro.user, appt)
        appts.cancel_appointment(self.patient, appt)
        self.assertTrue(self.slot.is_bookable)
        self.book(user=make_patient('next@example.com'))

    def test_cannot_cancel_closed_appointment(self):
        appt = self.book()
        appts.reject_appointment(self.pro.user, appt)
        with self.assertRaisesMessage(ValidationError, 'Rejected appointment cannot be cancelled'):
            appts.cancel_appointment(self.patient, appt)

    def test_cancelled_appointment_cannot_be_reopened(self):
        appt = self.book()
        appts.cancel_appointment(self.patient, appt)
        appt = Appointment.objects.get(pk=appt.pk)
        appt.status = Status.PENDING
        with self.assertRaises(ValidationError):
            appt.save()


class ProfessionalCancellationTests(BookingTestCase):
    REASON = 'Called to an emergency; cannot make this visit.'

    def setUp(self):
        super().setUp()
        self.appt = self.book()
        self.pro_user = self.pro.user
        appts.accept_appointment(self.pro_user, self.appt)

    def test_professional_cancels_accepted_appointment(self):
        appts.professional_cancel_appointment(self.pro_user, self.appt, f'  {self.REASON}  ')
        record = Appointment.objects.get(pk=self.appt.pk)
        self.assertEqual(record.status, Status.CANCELLED)
        self.assertEqual(record.cancelled_by, CancelledBy.PROFESSIONAL)
        self.assertEqual(record.cancellation_reason, self.REASON)
        self.assertIsNotNone(record.cancelled_at)
        # The caller's object is updated too.
        self.assertEqual((self.appt.status, self.appt.cancellation_reason), (Status.CANCELLED, self.REASON))
        # History: the record, its patient, slot and times are all kept.
        self.assertEqual(record.slot, self.slot)
        self.assertEqual(list(appts.patient_appointments(self.patient)), [record])

    def test_reason_required(self):
        for reason in ('', '   ', None):
            with self.subTest(reason=reason):
                with self.assertRaisesMessage(ValidationError, 'Give a reason'):
                    appts.professional_cancel_appointment(self.pro_user, self.appt, reason)
        self.assertEqual(Appointment.objects.get(pk=self.appt.pk).status, Status.ACCEPTED)

    def test_reason_required_by_the_model_and_database(self):
        appt = Appointment.objects.get(pk=self.appt.pk)
        appt.status, appt.cancelled_by = Status.CANCELLED, CancelledBy.PROFESSIONAL
        with self.assertRaisesMessage(ValidationError, 'Give a reason'):
            appt.save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Appointment.objects.filter(pk=appt.pk).update(
                status=Status.CANCELLED, cancelled_by=CancelledBy.PROFESSIONAL,
                cancelled_at=kampala_now(), cancellation_reason='',
            )
        with self.assertRaises(IntegrityError), transaction.atomic():
            # Cancelled without recording who cancelled.
            Appointment.objects.filter(pk=appt.pk).update(status=Status.CANCELLED)

    def test_patient_reason_is_optional_and_kept(self):
        appts.cancel_appointment(self.patient, self.appt)
        record = Appointment.objects.get(pk=self.appt.pk)
        self.assertEqual((record.cancelled_by, record.cancellation_reason), (CancelledBy.PATIENT, ''))
        other = self.book(slot=make_slot(self.pro, start=11, end=12))
        appts.cancel_appointment(self.patient, other, reason='Feeling better.')
        self.assertEqual(Appointment.objects.get(pk=other.pk).cancellation_reason, 'Feeling better.')

    def test_only_accepted_appointments_can_be_cancelled_by_professional(self):
        pending = self.book(user=make_patient('b@example.com'), slot=make_slot(self.pro, start=11, end=12))
        with self.assertRaisesMessage(ValidationError, 'Pending appointment cannot be cancelled'):
            appts.professional_cancel_appointment(self.pro_user, pending, self.REASON)
        appts.reject_appointment(self.pro_user, pending)  # pending requests are rejected instead
        with self.assertRaisesMessage(ValidationError, 'Rejected appointment cannot be cancelled'):
            appts.professional_cancel_appointment(self.pro_user, pending, self.REASON)

    def test_closed_appointments_cannot_be_cancelled(self):
        with at_kampala(tomorrow(), 10, 30):
            appts.complete_appointment(self.pro_user, self.appt)
        with self.assertRaisesMessage(ValidationError, 'Completed appointment cannot be cancelled'):
            appts.professional_cancel_appointment(self.pro_user, self.appt, self.REASON)
        with self.assertRaisesMessage(ValidationError, 'Completed appointment cannot be cancelled'):
            appts.cancel_appointment(self.patient, self.appt)

    def test_cannot_cancel_twice_or_change_the_reason(self):
        appts.professional_cancel_appointment(self.pro_user, self.appt, self.REASON)
        with self.assertRaisesMessage(ValidationError, 'Cancelled appointment cannot be cancelled'):
            appts.professional_cancel_appointment(self.pro_user, self.appt, 'Another reason')
        record = Appointment.objects.get(pk=self.appt.pk)
        record.cancellation_reason = 'Rewritten'
        with self.assertRaisesMessage(ValidationError, 'closed appointment cannot be edited'):
            record.save()
        self.assertEqual(Appointment.objects.get(pk=self.appt.pk).cancellation_reason, self.REASON)

    def test_other_professional_cannot_cancel(self):
        other = make_professional('other-pro@example.com', 'RN/2002', self.reviewer)
        with self.assertRaises(Appointment.DoesNotExist):
            appts.professional_cancel_appointment(other.user, self.appt, self.REASON)
        with self.assertRaises(Appointment.DoesNotExist):
            appts.professional_cancel_appointment(self.patient, self.appt, self.REASON)
        self.assertEqual(Appointment.objects.get(pk=self.appt.pk).status, Status.ACCEPTED)

    def test_cancellation_details_only_on_cancelled_appointments(self):
        appt = Appointment.objects.get(pk=self.appt.pk)
        appt.cancellation_reason = 'Not cancelled though'
        with self.assertRaisesMessage(ValidationError, 'Only a cancelled appointment'):
            appt.save()

    # -- Availability restoration --------------------------------------------

    def test_future_slot_is_restored(self):
        self.assertFalse(self.slot.is_bookable)
        appts.professional_cancel_appointment(self.pro_user, self.appt, self.REASON)
        self.assertTrue(appts.slot_reopened(self.appt))
        self.assertTrue(availability_services.bookable_slots().filter(pk=self.slot.pk).exists())
        self.assertEqual(list(search_professionals(available=True)), [self.pro])
        rebooked = self.book(user=make_patient('next@example.com'))
        self.assertEqual(rebooked.slot, self.slot)

    def test_slot_not_restored_once_started_or_past(self):
        with at_kampala(tomorrow(), 9, 30):  # visit already under way
            appts.professional_cancel_appointment(self.pro_user, self.appt, self.REASON)
            self.assertFalse(appts.slot_reopened(self.appt))
            with self.assertRaisesMessage(ValidationError, 'already started or passed'):
                self.book(user=make_patient('late@example.com'))
        with at_kampala(tomorrow() + timedelta(days=1), 8):
            self.assertFalse(availability_services.bookable_slots().exists())

    def test_slot_not_restored_if_marked_unavailable(self):
        availability_services.set_slot_availability(self.pro_user, self.slot, False)
        appts.professional_cancel_appointment(self.pro_user, self.appt, self.REASON)
        self.assertFalse(appts.slot_reopened(self.appt))
        self.assertFalse(AvailabilitySlot.objects.get(pk=self.slot.pk).is_available)  # choice kept

    def test_slot_not_restored_if_professional_no_longer_verified(self):
        appts.professional_cancel_appointment(self.pro_user, self.appt, self.REASON)
        self.pro.verification_records.get(status=VerificationStatus.VERIFIED).mark_expired()
        self.assertFalse(appts.slot_reopened(self.appt))
        self.assertTrue(AvailabilitySlot.objects.filter(pk=self.slot.pk).exists())  # never deleted

    def test_cancelled_slot_still_cannot_be_deleted(self):
        appts.professional_cancel_appointment(self.pro_user, self.appt, self.REASON)
        with self.assertRaisesMessage(ValidationError, 'Mark it unavailable instead'):
            availability_services.delete_slot(self.pro_user, self.slot)


class AccessTests(BookingTestCase):
    """Patients and professionals only see and act on their own appointments."""

    def setUp(self):
        super().setUp()
        self.appt = self.book()
        self.other_patient = make_patient('other@example.com')
        self.other_pro = make_professional('other-pro@example.com', 'RN/2002', self.reviewer)

    def test_other_patient_cannot_view_or_cancel(self):
        self.assertFalse(appts.patient_appointments(self.other_patient).exists())
        with self.assertRaises(Appointment.DoesNotExist):
            appts.get_appointment(self.other_patient, self.appt.pk)
        with self.assertRaises(Appointment.DoesNotExist):
            appts.cancel_appointment(self.other_patient, self.appt)
        self.assertEqual(Appointment.objects.get(pk=self.appt.pk).status, Status.PENDING)

    def test_other_professional_cannot_view_or_act(self):
        user = self.other_pro.user
        self.assertFalse(appts.professional_appointments(user).exists())
        with self.assertRaises(Appointment.DoesNotExist):
            appts.get_appointment(user, self.appt.pk)
        for action in (appts.accept_appointment, appts.reject_appointment, appts.complete_appointment):
            with self.subTest(action=action.__name__), self.assertRaises(Appointment.DoesNotExist):
                action(user, self.appt)
        self.assertEqual(Appointment.objects.get(pk=self.appt.pk).status, Status.PENDING)

    def test_roles_cannot_use_each_others_actions(self):
        with self.assertRaises(Appointment.DoesNotExist):
            appts.accept_appointment(self.patient, self.appt)  # patient accepting own request
        with self.assertRaises(Appointment.DoesNotExist):
            appts.cancel_appointment(self.pro.user, self.appt)  # professional using patient cancel
        with self.assertRaises(PermissionDenied):
            appts.patient_appointments(self.pro.user)
        with self.assertRaises(PermissionDenied):
            appts.professional_appointments(self.patient)

    def test_people_with_no_role_see_nothing(self):
        self.assertFalse(appts.visible_appointments(self.reviewer).exists())


class SlotProtectionTests(BookingTestCase):
    def test_booked_slot_time_cannot_change(self):
        self.book()
        with self.assertRaisesMessage(ValidationError, 'its time cannot be changed'):
            availability_services.update_slot(self.pro.user, self.slot, start_time=time(8))
        # Marking it unavailable is allowed and does not affect the booking.
        availability_services.set_slot_availability(self.pro.user, self.slot, False)
        self.assertEqual(Appointment.objects.get().status, Status.PENDING)

    def test_slot_with_appointments_cannot_be_deleted(self):
        appt = self.book()
        appts.cancel_appointment(self.patient, appt)
        with self.assertRaisesMessage(ValidationError, 'Mark it unavailable instead'):
            availability_services.delete_slot(self.pro.user, self.slot)
        self.assertTrue(AvailabilitySlot.objects.filter(pk=self.slot.pk).exists())

    def test_freed_slot_time_can_change_again(self):
        appts.cancel_appointment(self.patient, self.book())
        availability_services.update_slot(self.pro.user, self.slot, start_time=time(8))

    def test_appointments_cannot_be_deleted_or_moved(self):
        appt = self.book()
        with self.assertRaises(ValidationError):
            appt.delete()
        appt.slot = make_slot(self.pro, start=11, end=12)
        with self.assertRaisesMessage(ValidationError, 'cannot be changed after booking'):
            appt.save()


class AdminTests(BookingTestCase):
    def setUp(self):
        super().setUp()
        self.appt = self.book()
        self.admin = User.objects.create_superuser('admin@example.com', None, first_name='A', last_name='B')
        self.client.force_login(self.admin)

    def test_pages_load_and_search(self):
        changelist = reverse('admin:appointments_appointment_changelist')
        self.assertContains(self.client.get(changelist, {'q': 'patient@example.com'}), 'Dressing changes')
        self.assertContains(self.client.get(changelist, {'status__exact': 'pending'}), 'Dressing changes')
        change = reverse('admin:appointments_appointment_change', args=[self.appt.pk])
        response = self.client.get(change)
        self.assertContains(response, 'Patient profile')
        self.assertContains(response, 'Professional profile')
        self.assertEqual(self.client.get(reverse('admin:appointments_appointment_add')).status_code, 200)

    def test_admin_status_change_follows_rules(self):
        change = reverse('admin:appointments_appointment_change', args=[self.appt.pk])
        data = {'address': self.appt.address, 'district': self.appt.district,
                'contact_number': self.appt.contact_number, 'notes': '', 'status': 'cancelled',
                'cancellation_reason': ''}
        # An administrator must give a reason.
        self.assertContains(self.client.post(change, data), 'Give a reason for cancelling')
        self.assertEqual(Appointment.objects.get(pk=self.appt.pk).status, Status.PENDING)
        data['cancellation_reason'] = 'Duplicate request reported by the patient by phone.'
        self.assertEqual(self.client.post(change, data).status_code, 302)
        appt = Appointment.objects.get(pk=self.appt.pk)
        self.assertEqual((appt.status, appt.cancelled_by), (Status.CANCELLED, CancelledBy.ADMINISTRATOR))
        self.assertIsNotNone(appt.cancelled_at)
        data['status'] = 'pending'
        self.assertContains(self.client.post(change, data), 'cannot be changed to Pending')
        # The cancellation record cannot be rewritten afterwards.
        data.update(status='cancelled', cancellation_reason='Something else')
        self.assertContains(self.client.post(change, data), 'closed appointment cannot be edited')

    def test_no_delete(self):
        url = reverse('admin:appointments_appointment_delete', args=[self.appt.pk])
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_admin_add_reports_double_booking(self):
        other = make_patient('other@example.com')
        response = self.client.post(reverse('admin:appointments_appointment_add'), {
            'patient': other.patient_profile.pk, 'professional': self.pro.pk,
            'service': self.dressing.pk, 'slot': self.slot.pk, 'address': 'Plot 1',
            'district': 'Kampala', 'contact_number': '+256700000001', 'status': 'pending',
        })
        self.assertContains(response, 'already been booked')
        self.assertEqual(Appointment.objects.count(), 1)


@tag('concurrency', 'slow')
class ConcurrentBookingTests(TransactionTestCase):
    """
    Two patients booking the same slot at the same moment: exactly one succeeds.

    Uses real threads and real database transactions (TransactionTestCase),
    so it is slower than the other tests. Tagged so it can be run on its own
    or left out of quick runs; see BACKEND/TESTING.md. Run it before merging
    any change to booking, slots or locking.
    """

    serialized_rollback = True  # keep the seeded service catalogue for later tests

    def test_simultaneous_requests(self):
        reviewer = make_reviewer()
        pro = make_professional('nurse@example.com', 'RN/1001', reviewer)
        slot = make_slot(pro)
        patients = [make_patient(f'p{i}@example.com') for i in range(2)]
        dressing = service('Dressing changes')
        barrier = threading.Barrier(2)
        outcomes = []

        def attempt(user):
            try:
                barrier.wait()
                appts.request_appointment(user, professional=pro, slot=slot, service=dressing)
                outcomes.append('booked')
            except ValidationError:
                outcomes.append('refused')
            finally:
                connection.close()

        threads = [threading.Thread(target=attempt, args=(u,)) for u in patients]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(outcomes), ['booked', 'refused'])
        self.assertEqual(Appointment.objects.filter(slot=slot).count(), 1)
