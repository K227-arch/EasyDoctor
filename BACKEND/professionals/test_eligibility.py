"""
The shared eligibility rule (professionals.eligibility) and every place that
uses it: search, slots, new appointments and acceptance. Existing
appointments are grandfathered. All records exist only in the test database.
"""
from datetime import date

from django.core.exceptions import ValidationError
from django.test import TestCase

from appointments import services as appts
from appointments.models import Appointment, AppointmentStatus as Status
from appointments.tests import (
    at_kampala,
    make_patient,
    make_professional,
    make_reviewer,
    make_slot,
    service,
    tomorrow,
)
from availability.models import AvailabilitySlot
from discovery.search import get_discoverable_professional, search_professionals
from hospitals.models import ApprovalStatus, HospitalAffiliation
from hospitals.testing import approve_affiliation, approved_hospital
from services.models import ProfessionalService
from verification.models import VerificationStatus
from verification.services import is_professional_verified

from .eligibility import (
    Eligibility,
    check_eligibility,
    eligible_professionals,
    is_professional_eligible,
)


class EligibilityTestCase(TestCase):
    """A verified professional with an active service but no affiliation yet."""

    def setUp(self):
        self.reviewer = make_reviewer()
        self.pro = make_professional('nurse@example.com', 'RN/2001', self.reviewer, affiliated=False)

    def assertEligible(self, professional, expected):
        # The per-condition check and the queryset must always agree.
        self.assertEqual(is_professional_eligible(professional), expected)
        self.assertEqual(check_eligibility(professional).eligible, expected)
        self.assertEqual(eligible_professionals().filter(pk=professional.pk).exists(), expected)


class EligibilityRuleTests(EligibilityTestCase):
    def test_verified_with_service_but_no_affiliation_is_not_eligible(self):
        self.assertEligible(self.pro, False)
        self.assertEqual(check_eligibility(self.pro).missing, ['affiliated'])

    def test_all_conditions_met_is_eligible(self):
        approve_affiliation(self.pro)
        self.assertEligible(self.pro, True)
        self.assertEqual(check_eligibility(self.pro), Eligibility(True, True, True, True, True))

    def test_pending_affiliation_does_not_count(self):
        approve_affiliation(self.pro, status=ApprovalStatus.PENDING)
        self.assertEligible(self.pro, False)

    def test_rejected_affiliation_does_not_count(self):
        approve_affiliation(self.pro, status=ApprovalStatus.REJECTED)
        self.assertEligible(self.pro, False)

    def test_approved_affiliation_with_pending_hospital_does_not_count(self):
        # The model refuses an approved affiliation at a pending hospital, so
        # the hospital is set back to Pending directly in the database.
        affiliation = approve_affiliation(self.pro)
        type(affiliation.hospital).objects.filter(pk=affiliation.hospital_id).update(
            status=ApprovalStatus.PENDING,
        )
        self.assertEligible(self.pro, False)

    def test_hospital_rejected_after_approval_removes_eligibility(self):
        affiliation = approve_affiliation(self.pro)
        self.assertEligible(self.pro, True)
        affiliation.hospital.reject()
        self.assertEligible(self.pro, False)
        # Nothing is deleted: the affiliation record is kept as it was.
        affiliation.refresh_from_db()
        self.assertEqual(affiliation.status, ApprovalStatus.APPROVED)

    def test_one_valid_affiliation_among_several_is_enough(self):
        rejected_hospital = approved_hospital('Closed General Hospital')
        approve_affiliation(self.pro, hospital=rejected_hospital)
        rejected_hospital.reject()
        approve_affiliation(self.pro, hospital=approved_hospital('Other General Hospital'),
                            status=ApprovalStatus.PENDING)
        self.assertEligible(self.pro, False)
        approve_affiliation(self.pro)  # one approved affiliation with an approved hospital
        self.assertEligible(self.pro, True)
        self.assertEqual(eligible_professionals().filter(pk=self.pro.pk).count(), 1)

    def test_unverified_professional_with_affiliation_is_not_eligible(self):
        unverified = make_professional('new@example.com', 'RN/2002', reviewer=None, affiliated=False)
        approve_affiliation(unverified)
        self.assertEligible(unverified, False)
        self.assertEqual(check_eligibility(unverified).missing, ['verified'])

    def test_inactive_account_is_not_eligible(self):
        approve_affiliation(self.pro)
        self.pro.user.is_active = False
        self.pro.user.save()
        self.assertEligible(self.pro, False)
        self.assertEqual(check_eligibility(self.pro).missing, ['active'])

    def test_no_active_service_is_not_eligible(self):
        approve_affiliation(self.pro)
        ProfessionalService.objects.filter(professional=self.pro).delete()
        self.assertEligible(self.pro, False)
        self.assertEqual(check_eligibility(self.pro).missing, ['has_service'])

    def test_incomplete_profile_is_not_eligible(self):
        approve_affiliation(self.pro)
        type(self.pro).objects.filter(pk=self.pro.pk).update(qualification='')
        self.assertEligible(self.pro, False)
        self.assertEqual(check_eligibility(self.pro).missing, ['profile_complete'])

    def test_practice_type_no_longer_matters(self):
        approve_affiliation(self.pro)
        type(self.pro).objects.filter(pk=self.pro.pk).update(practice_type='')
        self.assertEligible(self.pro, True)


class VerificationAndAffiliationStaySeparateTests(EligibilityTestCase):
    def test_approving_hospital_and_affiliation_does_not_verify_a_licence(self):
        unverified = make_professional('new@example.com', 'RN/2003', reviewer=None, affiliated=False)
        hospital = approved_hospital('Fresh General Hospital', status=ApprovalStatus.PENDING)
        affiliation = HospitalAffiliation.objects.create(
            hospital=hospital, professional=unverified, position='Nurse', start_date=date(2024, 1, 1),
        )
        hospital.approve()
        affiliation.approve()
        self.assertFalse(is_professional_verified(unverified))
        self.assertEqual(
            unverified.verification_records.get().status, VerificationStatus.PENDING,
        )

    def test_rejecting_a_hospital_does_not_touch_verification(self):
        affiliation = approve_affiliation(self.pro)
        affiliation.hospital.reject()
        self.assertTrue(is_professional_verified(self.pro))


class SearchAndSlotTests(EligibilityTestCase):
    def setUp(self):
        super().setUp()
        self.slot = make_slot(self.pro)

    def test_professional_without_affiliation_is_hidden(self):
        self.assertNotIn(self.pro, search_professionals())
        self.assertIsNone(get_discoverable_professional(self.pro.pk))
        self.assertFalse(AvailabilitySlot.objects.bookable().filter(pk=self.slot.pk).exists())
        self.assertFalse(self.slot.is_bookable)

    def test_professional_with_affiliation_appears(self):
        approve_affiliation(self.pro)
        self.assertIn(self.pro, search_professionals())
        self.assertEqual(get_discoverable_professional(self.pro.pk), self.pro)
        self.assertTrue(AvailabilitySlot.objects.bookable().filter(pk=self.slot.pk).exists())
        self.assertTrue(self.slot.is_bookable)

    def test_slots_are_kept_while_hidden(self):
        affiliation = approve_affiliation(self.pro)
        affiliation.hospital.reject()
        self.assertTrue(AvailabilitySlot.objects.filter(pk=self.slot.pk).exists())
        self.assertFalse(self.slot.is_bookable)


class NewAppointmentTests(EligibilityTestCase):
    def setUp(self):
        super().setUp()
        self.patient = make_patient()
        self.slot = make_slot(self.pro)

    def book(self):
        return appts.request_appointment(
            self.patient, professional=self.pro, slot=self.slot, service=service('Dressing changes'),
        )

    def test_request_rejected_without_affiliation(self):
        with self.assertRaisesMessage(ValidationError, 'does not have an approved hospital affiliation'):
            self.book()
        self.assertFalse(Appointment.objects.exists())

    def test_request_rejected_after_hospital_rejection(self):
        approve_affiliation(self.pro).hospital.reject()
        with self.assertRaisesMessage(ValidationError, 'does not have an approved hospital affiliation'):
            self.book()

    def test_request_accepted_with_affiliation_and_marked_as_new_rule(self):
        approve_affiliation(self.pro)
        appointment = self.book()
        self.assertTrue(appointment.affiliation_required)

    def test_new_appointment_cannot_opt_out_of_the_rule(self):
        approve_affiliation(self.pro)
        appointment = Appointment(
            patient=self.patient.patient_profile, professional=self.pro, slot=self.slot,
            service=service('Dressing changes'), address='Plot 1', district='Kampala',
            contact_number='+256700111222', affiliation_required=False,
        )
        with self.assertRaises(ValidationError) as caught:
            appointment.save()
        self.assertIn('affiliation_required', caught.exception.message_dict)

    def test_accepting_a_new_appointment_needs_eligibility_now(self):
        affiliation = approve_affiliation(self.pro)
        appointment = self.book()
        affiliation.reject()
        with self.assertRaisesMessage(ValidationError, 'approved affiliation with an approved hospital'):
            appts.accept_appointment(self.pro.user, appointment)
        self.assertEqual(Appointment.objects.get(pk=appointment.pk).status, Status.PENDING)
        # The patient can still cancel it, and the professional can still reject it.
        appts.reject_appointment(self.pro.user, appointment)
        self.assertEqual(Appointment.objects.get(pk=appointment.pk).status, Status.REJECTED)


class GrandfatheredAppointmentTests(EligibilityTestCase):
    """Appointments that existed before the rule: affiliation_required=False."""

    def setUp(self):
        super().setUp()
        self.patient = make_patient()
        self.slot = make_slot(self.pro)
        # Book while eligible, then turn the row into a pre-rule appointment
        # (as the migration does) and take the affiliation away.
        affiliation = approve_affiliation(self.pro)
        self.appointment = appts.request_appointment(
            self.patient, professional=self.pro, slot=self.slot, service=service('Dressing changes'),
        )
        Appointment.objects.filter(pk=self.appointment.pk).update(affiliation_required=False)
        self.appointment.refresh_from_db()
        affiliation.reject()
        self.assertFalse(is_professional_eligible(self.pro))

    def test_pending_appointment_can_still_be_accepted_and_completed(self):
        appts.accept_appointment(self.pro.user, self.appointment)
        self.assertEqual(Appointment.objects.get(pk=self.appointment.pk).status, Status.ACCEPTED)
        with at_kampala(tomorrow(), 10, 15):
            appts.complete_appointment(self.pro.user, self.appointment)
        self.assertEqual(Appointment.objects.get(pk=self.appointment.pk).status, Status.COMPLETED)

    def test_earlier_rule_still_applies_verification_is_required(self):
        verification = self.pro.verification_records.get(status=VerificationStatus.VERIFIED)
        verification.mark_expired()
        with self.assertRaisesMessage(ValidationError, 'Your verification is not current'):
            appts.accept_appointment(self.pro.user, self.appointment)

    def test_accepted_appointment_can_be_cancelled_by_either_side(self):
        appts.accept_appointment(self.pro.user, self.appointment)
        appts.professional_cancel_appointment(self.pro.user, self.appointment, 'Unwell today.')
        appointment = Appointment.objects.get(pk=self.appointment.pk)
        self.assertEqual(appointment.status, Status.CANCELLED)
        self.assertFalse(appointment.affiliation_required)  # history kept as it was

    def test_patient_can_cancel(self):
        appts.cancel_appointment(self.patient, self.appointment)
        self.assertEqual(Appointment.objects.get(pk=self.appointment.pk).status, Status.CANCELLED)

    def test_appointment_is_not_hidden_or_deleted(self):
        self.assertEqual(list(appts.patient_appointments(self.patient)), [self.appointment])
        self.assertEqual(list(appts.professional_appointments(self.pro.user)), [self.appointment])

    def test_slot_still_held_against_double_booking(self):
        other = make_patient('other@example.com')
        approve_affiliation(self.pro)  # eligible again, so only the slot rule can refuse
        with self.assertRaisesMessage(ValidationError, 'already been booked'):
            appts.request_appointment(
                other, professional=self.pro, slot=self.slot, service=service('Dressing changes'),
            )

    def test_marker_cannot_be_changed_later(self):
        self.appointment.affiliation_required = True
        with self.assertRaises(ValidationError) as caught:
            self.appointment.save()
        self.assertIn('affiliation_required', caught.exception.message_dict)
