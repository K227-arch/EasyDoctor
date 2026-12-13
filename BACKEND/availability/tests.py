from datetime import datetime, time, timedelta
from datetime import timezone as dt_timezone
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from professionals.models import ProfessionalProfile
from verification.models import OFFICIAL_PORTAL_URL, VerificationStatus
from verification.services import is_professional_verified

from . import services as slots
from .models import KAMPALA, AvailabilitySlot, kampala_now

User = get_user_model()

# All users, profiles and slots exist only in the temporary test database.
# Users have no password (hashing is slow); admin tests use force_login.


def make_user(email, **extra):
    extra.setdefault('first_name', 'Test')
    extra.setdefault('last_name', 'User')
    return User.objects.create_user(email, None, **extra)


def make_professional(email='nurse@example.com', reg_no='RN/1001', last_name='Nurse'):
    user = make_user(email, role=User.Role.HEALTHCARE_PROFESSIONAL, last_name=last_name)
    return ProfessionalProfile.objects.create(
        user=user,
        professional_title=ProfessionalProfile.ProfessionalTitle.NURSE,
        registration_number=reg_no,
        professional_council=ProfessionalProfile.ProfessionalCouncil.UNMC,
        qualification='Diploma in Nursing',
        years_of_experience=4,
        district='Kampala',
        practice_type=ProfessionalProfile.PracticeType.INDEPENDENT,
    )


def make_reviewer():
    user = make_user('reviewer@example.com', role=User.Role.ADMINISTRATOR, is_staff=True)
    user.user_permissions.add(Permission.objects.get(codename='review_professionalverification'))
    return User.objects.get(pk=user.pk)


def decide(professional, status, reviewer, **extra):
    """Record a decision on the professional's open (Pending) verification."""
    record = professional.verification_records.get(status=VerificationStatus.PENDING)
    return record.record_decision(
        status=status, checked_by=reviewer,
        source_reference=f'{OFFICIAL_PORTAL_URL} - searched by registration number',
        notes=extra.pop('notes', 'Checked.'), **extra,
    )


def tomorrow():
    return kampala_now().date() + timedelta(days=1)


def slot(professional, day=None, start=(9, 0), end=(10, 0), **extra):
    return AvailabilitySlot.objects.create(
        professional=professional, date=day or tomorrow(),
        start_time=time(*start), end_time=time(*end), **extra,
    )


def at_kampala(day, hour, minute=0):
    """Patch 'now' to the given Kampala wall-clock time."""
    moment = datetime.combine(day, time(hour, minute), tzinfo=KAMPALA)
    return mock.patch('django.utils.timezone.now', return_value=moment)


class SlotCreationTests(TestCase):
    def setUp(self):
        self.pro = make_professional()

    def test_create_slot(self):
        s = slot(self.pro)
        s.refresh_from_db()
        self.assertTrue(s.is_available)
        self.assertEqual(list(self.pro.availability_slots.all()), [s])
        self.assertIsNotNone(s.created_at)
        self.assertIsNotNone(s.updated_at)

    def test_several_slots_including_back_to_back(self):
        slot(self.pro, start=(9, 0), end=(10, 0))
        slot(self.pro, start=(10, 0), end=(12, 0))  # starts when the first ends
        slot(self.pro, day=tomorrow() + timedelta(days=1), start=(9, 0), end=(10, 0))
        self.assertEqual(self.pro.availability_slots.count(), 3)

    def test_times_are_kampala_times(self):
        s = slot(self.pro, start=(9, 0), end=(10, 0))
        self.assertEqual(s.start_datetime.utcoffset(), timedelta(hours=3))
        self.assertEqual(s.start_datetime.astimezone(dt_timezone.utc).hour, 6)


class TimeValidationTests(TestCase):
    def setUp(self):
        self.pro = make_professional()

    def test_end_must_be_after_start(self):
        for start, end in (((10, 0), (9, 0)), ((10, 0), (10, 0))):
            with self.subTest(start=start, end=end):
                with self.assertRaisesMessage(ValidationError, 'end time must be later'):
                    slot(self.pro, start=start, end=end)
        self.assertFalse(AvailabilitySlot.objects.exists())

    def test_database_also_rejects_end_before_start(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            AvailabilitySlot.objects.bulk_create([AvailabilitySlot(
                professional=self.pro, date=tomorrow(), start_time=time(10), end_time=time(9),
            )])


class OverlapTests(TestCase):
    def setUp(self):
        self.pro = make_professional()
        self.existing = slot(self.pro, start=(9, 0), end=(12, 0))

    def test_overlapping_slots_rejected(self):
        cases = [((8, 0), (9, 30)), ((11, 0), (13, 0)), ((10, 0), (11, 0)),
                 ((8, 0), (13, 0)), ((9, 0), (12, 0))]
        for start, end in cases:
            with self.subTest(start=start, end=end):
                with self.assertRaisesMessage(ValidationError, 'overlaps another slot'):
                    slot(self.pro, start=start, end=end)
        self.assertEqual(AvailabilitySlot.objects.count(), 1)

    def test_other_professional_or_date_may_overlap(self):
        other = make_professional('midwife@example.com', 'RM/2002')
        slot(other, start=(9, 0), end=(12, 0))
        slot(self.pro, day=tomorrow() + timedelta(days=1), start=(9, 0), end=(12, 0))
        self.assertEqual(AvailabilitySlot.objects.count(), 3)

    def test_editing_a_slot_does_not_clash_with_itself(self):
        self.existing.end_time = time(11, 0)
        self.existing.save()

    def test_editing_into_an_overlap_rejected(self):
        later = slot(self.pro, start=(13, 0), end=(14, 0))
        later.start_time = time(11, 30)
        with self.assertRaises(ValidationError):
            later.save()

    def test_unavailable_slots_still_count_as_overlaps(self):
        self.existing.is_available = False
        self.existing.save()
        with self.assertRaises(ValidationError):
            slot(self.pro, start=(10, 0), end=(11, 0))


class PastDateTests(TestCase):
    def setUp(self):
        self.pro = make_professional()
        self.today = kampala_now().date()

    def test_past_date_rejected(self):
        with self.assertRaisesMessage(ValidationError, 'date in the past'):
            slot(self.pro, day=self.today - timedelta(days=1))

    def test_today_already_ended_rejected_but_later_today_allowed(self):
        with at_kampala(self.today, 15, 0):
            with self.assertRaisesMessage(ValidationError, 'already passed today'):
                slot(self.pro, day=self.today, start=(9, 0), end=(10, 0))
            slot(self.pro, day=self.today, start=(14, 0), end=(16, 0))  # still running
            slot(self.pro, day=self.today, start=(17, 0), end=(18, 0))
        self.assertEqual(AvailabilitySlot.objects.count(), 2)

    def test_past_is_judged_in_kampala_time(self):
        # 22:30 UTC on day D is already 01:30 on D+1 in Kampala.
        day = self.today + timedelta(days=5)
        utc_moment = datetime.combine(day, time(22, 30), tzinfo=dt_timezone.utc)
        with mock.patch('django.utils.timezone.now', return_value=utc_moment), \
                timezone.override('UTC'):
            with self.assertRaisesMessage(ValidationError, 'date in the past'):
                slot(self.pro, day=day)
            slot(self.pro, day=day + timedelta(days=1), start=(9, 0), end=(10, 0))

    def test_old_slot_can_be_marked_unavailable_or_removed(self):
        s = slot(self.pro)
        with at_kampala(tomorrow() + timedelta(days=2), 8):
            s.is_available = False
            s.save()  # allowed: times unchanged
            s.start_time = time(8, 0)
            with self.assertRaisesMessage(ValidationError, 'date in the past'):
                s.save()
            s.refresh_from_db()
            s.delete()
        self.assertFalse(AvailabilitySlot.objects.exists())


class OwnershipTests(TestCase):
    """The service layer only lets professionals manage their own slots."""

    def setUp(self):
        self.owner = make_professional()
        self.other = make_professional('midwife@example.com', 'RM/2002')
        self.slot = slots.create_slot(
            self.owner.user, date=tomorrow(), start_time=time(9), end_time=time(10),
        )

    def assertUnchanged(self):
        fresh = AvailabilitySlot.objects.get(pk=self.slot.pk)
        self.assertEqual((fresh.start_time, fresh.end_time, fresh.is_available),
                         (time(9), time(10), True))
        self.assertEqual(fresh.professional, self.owner)

    def test_create_slot_is_for_the_acting_professional(self):
        self.assertEqual(self.slot.professional, self.owner)
        self.assertEqual(list(slots.my_slots(self.owner.user)), [self.slot])
        self.assertFalse(slots.my_slots(self.other.user).exists())

    def test_non_professionals_cannot_create(self):
        patient = make_user('patient@example.com', role=User.Role.PATIENT)
        admin_without_profile = make_user('a@example.com', role=User.Role.ADMINISTRATOR, is_staff=True)
        for user in (patient, admin_without_profile):
            with self.subTest(user=user.email), self.assertRaises(PermissionDenied):
                slots.create_slot(user, date=tomorrow(), start_time=time(11), end_time=time(12))
        self.assertEqual(AvailabilitySlot.objects.count(), 1)

    def test_other_professional_cannot_edit_toggle_or_delete(self):
        with self.assertRaises(PermissionDenied):
            slots.update_slot(self.other.user, self.slot, start_time=time(8))
        with self.assertRaises(PermissionDenied):
            slots.set_slot_availability(self.other.user, self.slot, False)
        with self.assertRaises(PermissionDenied):
            slots.delete_slot(self.other.user, self.slot)
        self.assertUnchanged()

    def test_inactive_owner_cannot_edit(self):
        self.owner.user.is_active = False
        self.owner.user.save()
        with self.assertRaises(PermissionDenied):
            slots.delete_slot(self.owner.user, self.slot)
        self.assertUnchanged()

    def test_owner_can_edit_and_delete(self):
        slots.update_slot(self.owner.user, self.slot, start_time=time(8), end_time=time(9, 30))
        slots.set_slot_availability(self.owner.user, self.slot, False)
        fresh = AvailabilitySlot.objects.get(pk=self.slot.pk)
        self.assertEqual((fresh.start_time, fresh.end_time, fresh.is_available),
                         (time(8), time(9, 30), False))
        slots.delete_slot(self.owner.user, self.slot)
        self.assertFalse(AvailabilitySlot.objects.exists())

    def test_professional_cannot_be_reassigned(self):
        with self.assertRaisesMessage(ValidationError, 'cannot be changed: professional'):
            slots.update_slot(self.owner.user, self.slot, professional=self.other)
        # The model refuses it too, whatever code path is used.
        self.slot.professional = self.other
        with self.assertRaisesMessage(ValidationError, 'another professional'):
            self.slot.save()
        self.assertUnchanged()

    def test_failed_update_changes_nothing(self):
        with self.assertRaises(ValidationError):
            slots.update_slot(self.owner.user, self.slot, end_time=time(8))
        self.assertEqual(self.slot.end_time, time(10))
        self.assertUnchanged()

    def test_staff_need_the_model_permission(self):
        staff = make_user('staff@example.com', role=User.Role.ADMINISTRATOR, is_staff=True)
        with self.assertRaises(PermissionDenied):
            slots.set_slot_availability(staff, self.slot, False)
        staff.user_permissions.add(Permission.objects.get(codename='change_availabilityslot'))
        staff = User.objects.get(pk=staff.pk)
        slots.set_slot_availability(staff, self.slot, False)
        self.assertFalse(AvailabilitySlot.objects.get(pk=self.slot.pk).is_available)


class PatientVisibilityTests(TestCase):
    """Only open slots of currently verified professionals are shown."""

    def setUp(self):
        from hospitals.testing import approve_affiliation
        from services.models import HomeCareService, ProfessionalService

        self.reviewer = make_reviewer()
        self.pro = make_professional()
        # Being bookable also needs an approved hospital affiliation and an
        # active service (professionals.eligibility); these tests are about verification.
        approve_affiliation(self.pro)
        ProfessionalService.objects.create(
            professional=self.pro, service=HomeCareService.objects.get(name='Dressing changes'),
        )
        self.slot = slot(self.pro)

    def visible(self):
        return list(slots.bookable_slots())

    def test_availability_does_not_verify_anyone(self):
        self.assertFalse(is_professional_verified(self.pro))
        self.assertEqual(
            list(self.pro.verification_records.values_list('status', flat=True)),
            [VerificationStatus.PENDING],
        )
        self.assertEqual(self.visible(), [])
        self.assertFalse(self.slot.is_bookable)

    def test_verified_professional_slots_are_shown(self):
        decide(self.pro, VerificationStatus.VERIFIED, self.reviewer)
        self.assertEqual(self.visible(), [self.slot])
        self.assertTrue(self.slot.is_bookable)
        self.assertEqual(list(slots.bookable_slots(self.pro)), [self.slot])

    def test_unavailable_or_ended_slots_are_not_shown(self):
        decide(self.pro, VerificationStatus.VERIFIED, self.reviewer)
        later = slot(self.pro, start=(14, 0), end=(15, 0), is_available=False)
        self.assertEqual(self.visible(), [self.slot])
        self.assertFalse(later.is_bookable)
        with at_kampala(tomorrow(), 10, 30):  # first slot has ended
            self.assertEqual(self.visible(), [])

    def test_rejected_professional_keeps_slots_but_they_are_hidden(self):
        decide(self.pro, VerificationStatus.REJECTED, self.reviewer, notes='Number not found.')
        self.assertEqual(self.visible(), [])
        self.assertTrue(AvailabilitySlot.objects.filter(pk=self.slot.pk, is_available=True).exists())

    def test_expired_verification_hides_slots_until_verified_again(self):
        record = decide(self.pro, VerificationStatus.VERIFIED, self.reviewer)
        record.mark_expired()
        slots.bookable_slots()  # evaluates without error
        self.assertEqual(self.visible(), [])
        self.assertTrue(AvailabilitySlot.objects.filter(pk=self.slot.pk).exists())

        # A new check is opened; once verified again the same slot reappears.
        self.pro.verification_records.create(
            registration_number=self.pro.registration_number,
            professional_council=self.pro.professional_council,
        )
        decide(self.pro, VerificationStatus.VERIFIED, self.reviewer)
        self.assertEqual(self.visible(), [self.slot])

    def test_changed_registration_hides_slots_until_reverified(self):
        decide(self.pro, VerificationStatus.VERIFIED, self.reviewer)
        self.pro.registration_number = 'RN/9999'
        self.pro.save()
        self.assertEqual(self.visible(), [])


class AvailabilityAdminTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            'admin@example.com', None, first_name='Ad', last_name='Min',
        )
        self.client.force_login(self.admin)
        self.pro = make_professional(last_name='Nakato')
        self.other = make_professional('midwife@example.com', 'RM/2002', last_name='Achieng')
        self.slot = slot(self.pro)
        slot(self.other)
        self.url = reverse('admin:availability_availabilityslot_changelist')

    def test_changelist_search_and_filters(self):
        self.assertContains(self.client.get(self.url), 'nurse@example.com')
        response = self.client.get(self.url, {'q': 'Nakato'})
        self.assertContains(response, 'nurse@example.com')
        self.assertNotContains(response, 'midwife@example.com')
        for params in ({'is_available__exact': '1'}, {'period': 'upcoming'}, {'period': 'past'},
                       {'verified': 'yes'}, {'verified': 'no'}, {'date__gte': str(tomorrow())}):
            with self.subTest(params=params):
                self.assertEqual(self.client.get(self.url, params).status_code, 200)
        self.assertNotContains(self.client.get(self.url, {'verified': 'yes'}), 'nurse@example.com')

    def test_change_page_shows_professional_link(self):
        response = self.client.get(
            reverse('admin:availability_availabilityslot_change', args=[self.slot.pk])
        )
        self.assertContains(response, 'Open professional profile')

    def test_admin_add_reports_overlap(self):
        response = self.client.post(reverse('admin:availability_availabilityslot_add'), {
            'professional': self.pro.pk, 'date': str(tomorrow()),
            'start_time': '09:30', 'end_time': '10:30', 'is_available': 'on',
        })
        self.assertContains(response, 'overlaps another slot')
        self.assertEqual(self.pro.availability_slots.count(), 1)
