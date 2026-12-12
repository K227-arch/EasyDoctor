from datetime import timedelta
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from appointments import services as appts
from appointments.models import Appointment, AppointmentStatus as Status
from appointments.tests import (
    at_kampala, make_patient, make_professional, make_reviewer, make_slot, service, tomorrow,
)

from . import channels, events
from . import services as inbox
from .models import Notification, NotificationType as Type

User = get_user_model()

# All users, appointments and notifications exist only in the temporary test
# database. Helpers are shared with the appointments tests.


class NotificationTestCase(TestCase):
    def setUp(self):
        self.reviewer = make_reviewer()
        self.patient = make_patient()
        self.pro = make_professional('nurse@example.com', 'RN/1001', self.reviewer)
        self.pro_user = self.pro.user
        self.slot = make_slot(self.pro)
        self.dressing = service('Dressing changes')

    def book(self, user=None, slot=None):
        return appts.request_appointment(
            user or self.patient, professional=self.pro, slot=slot or self.slot, service=self.dressing,
        )

    def types_for(self, user):
        return sorted(Notification.objects.filter(recipient=user).values_list('notification_type', flat=True))


class EventTests(NotificationTestCase):
    def test_submission_notifies_patient_and_professional(self):
        appt = self.book()
        self.assertEqual(self.types_for(self.patient), [Type.APPOINTMENT_SUBMITTED])
        self.assertEqual(self.types_for(self.pro_user), [Type.NEW_APPOINTMENT_REQUEST])
        to_pro = Notification.objects.get(recipient=self.pro_user)
        self.assertEqual(to_pro.appointment, appt)
        self.assertFalse(to_pro.is_read)
        self.assertIn('Test User has requested Dressing changes', to_pro.message)
        self.assertIn('(Kampala time)', to_pro.message)
        self.assertNotIn(appt.contact_number, to_pro.message)  # contact details stay on the appointment

    def test_acceptance_notifies_patient_only(self):
        appt = self.book()
        appts.accept_appointment(self.pro_user, appt)
        self.assertEqual(self.types_for(self.patient), [Type.APPOINTMENT_ACCEPTED, Type.APPOINTMENT_SUBMITTED])
        self.assertEqual(self.types_for(self.pro_user), [Type.NEW_APPOINTMENT_REQUEST])

    def test_rejection_notifies_patient_only(self):
        appt = self.book()
        appts.reject_appointment(self.pro_user, appt)
        self.assertIn(Type.APPOINTMENT_REJECTED, self.types_for(self.patient))
        self.assertEqual(self.types_for(self.pro_user), [Type.NEW_APPOINTMENT_REQUEST])

    def test_patient_cancellation_notifies_professional_only(self):
        appt = self.book()
        appts.accept_appointment(self.pro_user, appt)
        appts.cancel_appointment(self.patient, appt, reason='Feeling better.')
        self.assertEqual(self.types_for(self.pro_user), [Type.CANCELLED_BY_PATIENT, Type.NEW_APPOINTMENT_REQUEST])
        self.assertNotIn(Type.CANCELLED_BY_PATIENT, self.types_for(self.patient))
        note = Notification.objects.get(notification_type=Type.CANCELLED_BY_PATIENT)
        self.assertEqual(note.recipient, self.pro_user)
        self.assertIn('Feeling better.', note.message)

    def test_professional_cancellation_notifies_patient_with_reason(self):
        appt = self.book()
        appts.accept_appointment(self.pro_user, appt)
        appts.professional_cancel_appointment(self.pro_user, appt, 'Called to an emergency.')
        note = Notification.objects.get(notification_type=Type.CANCELLED_BY_PROFESSIONAL)
        self.assertEqual(note.recipient, self.patient)
        self.assertIn('Called to an emergency.', note.message)
        self.assertNotIn(Type.CANCELLED_BY_PROFESSIONAL, self.types_for(self.pro_user))

    def test_each_patient_and_professional_gets_their_own(self):
        other_patient = make_patient('other@example.com')
        other_pro = make_professional('other-pro@example.com', 'RN/2002', self.reviewer)
        first = self.book()
        other_slot = make_slot(other_pro, start=11, end=12)
        second = appts.request_appointment(other_patient, professional=other_pro,
                                           slot=other_slot, service=self.dressing)
        for appt, patient_user, pro_user in ((first, self.patient, self.pro_user),
                                             (second, other_patient, other_pro.user)):
            recipients = {n.recipient for n in appt.notifications.all()}
            self.assertEqual(recipients, {patient_user, pro_user})

    def test_notifications_kept_after_cancellation(self):
        appt = self.book()
        appts.cancel_appointment(self.patient, appt)
        self.assertEqual(appt.notifications.count(), 3)
        self.assertEqual(Appointment.objects.get(pk=appt.pk).status, Status.CANCELLED)


class DuplicateTests(NotificationTestCase):
    def test_repeated_action_creates_no_duplicates(self):
        appt = self.book()
        appts.accept_appointment(self.pro_user, appt)
        with self.assertRaises(ValidationError):
            appts.accept_appointment(self.pro_user, appt)  # retried
        self.assertEqual(Notification.objects.filter(notification_type=Type.APPOINTMENT_ACCEPTED).count(), 1)

    def test_replaying_an_event_returns_the_existing_notification(self):
        appt = self.book()
        appts.accept_appointment(self.pro_user, appt)
        events.appointment_accepted(appt)
        events.appointment_requested(appt)
        self.assertEqual(Notification.objects.count(), 3)

    def test_database_blocks_duplicates(self):
        self.book()
        existing = Notification.objects.get(recipient=self.patient)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Notification.objects.create(
                recipient=self.patient, notification_type=existing.notification_type,
                title='x', message='x', event_key=existing.event_key,
            )

    def test_rebooking_a_freed_slot_is_a_new_event(self):
        first = self.book()
        appts.cancel_appointment(self.patient, first)
        second = self.book()
        self.assertEqual(second.notifications.count(), 2)
        self.assertEqual(Notification.objects.filter(notification_type=Type.APPOINTMENT_SUBMITTED).count(), 2)


class FailedActionTests(NotificationTestCase):
    def test_failed_booking_creates_nothing(self):
        with self.assertRaises(ValidationError):
            appts.request_appointment(self.patient, professional=self.pro, slot=self.slot,
                                      service=service('Diabetes monitoring'))
        self.book()
        with self.assertRaises(ValidationError):  # slot already booked
            self.book(user=make_patient('late@example.com'))
        self.assertEqual(Notification.objects.count(), 2)  # only the successful booking

    def test_refused_actions_create_nothing(self):
        appt = self.book()
        other_pro = make_professional('other-pro@example.com', 'RN/2002', self.reviewer)
        before = Notification.objects.count()
        attempts = [
            lambda: appts.accept_appointment(other_pro.user, appt),
            lambda: appts.reject_appointment(other_pro.user, appt),
            lambda: appts.professional_cancel_appointment(self.pro_user, appt, 'x'),  # still pending
            lambda: appts.professional_cancel_appointment(self.pro_user, appt, ''),
            lambda: appts.cancel_appointment(make_patient('stranger@example.com'), appt),
        ]
        for attempt in attempts:
            with self.assertRaises((ValidationError, Appointment.DoesNotExist)):
                attempt()
        with at_kampala(tomorrow(), 9, 30), self.assertRaises(ValidationError):
            appts.accept_appointment(self.pro_user, appt)  # too late
        self.assertEqual(Notification.objects.count(), before)

    def test_notification_failure_undoes_the_action(self):
        appt = self.book()
        with mock.patch('notifications.events.appointment_accepted', side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                appts.accept_appointment(self.pro_user, appt)
        self.assertEqual(Appointment.objects.get(pk=appt.pk).status, Status.PENDING)
        with mock.patch('notifications.events.appointment_requested', side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.book(user=make_patient('second@example.com'), slot=make_slot(self.pro, start=11, end=12))
        self.assertEqual(Appointment.objects.count(), 1)


class ReadTests(NotificationTestCase):
    def setUp(self):
        super().setUp()
        self.appt = self.book()
        appts.accept_appointment(self.pro_user, self.appt)
        self.mine = list(inbox.user_notifications(self.patient))  # submitted + accepted

    def test_list_and_unread_count(self):
        self.assertEqual(len(self.mine), 2)
        self.assertEqual(inbox.unread_count(self.patient), 2)
        self.assertEqual(self.mine[0].notification_type, Type.APPOINTMENT_ACCEPTED)  # newest first

    def test_mark_one_as_read(self):
        note = inbox.mark_as_read(self.patient, self.mine[0].pk)
        self.assertTrue(note.is_read)
        self.assertIsNotNone(note.read_at)
        self.assertEqual(inbox.unread_count(self.patient), 1)
        first_read_at = note.read_at
        self.assertEqual(inbox.mark_as_read(self.patient, note.pk).read_at, first_read_at)  # unchanged

    def test_mark_all_as_read(self):
        self.assertEqual(inbox.mark_all_as_read(self.patient), 2)
        self.assertEqual(inbox.unread_count(self.patient), 0)
        self.assertEqual(inbox.mark_all_as_read(self.patient), 0)
        # The professional's notification is untouched.
        self.assertEqual(inbox.unread_count(self.pro_user), 1)


class AccessTests(NotificationTestCase):
    def setUp(self):
        super().setUp()
        self.book()
        self.patient_note = Notification.objects.get(recipient=self.patient)
        self.pro_note = Notification.objects.get(recipient=self.pro_user)

    def test_patient_cannot_see_or_change_professional_notifications(self):
        self.assertEqual(list(inbox.user_notifications(self.patient)), [self.patient_note])
        with self.assertRaises(Notification.DoesNotExist):
            inbox.get_notification(self.patient, self.pro_note.pk)
        with self.assertRaises(Notification.DoesNotExist):
            inbox.mark_as_read(self.patient, self.pro_note.pk)
        self.assertFalse(Notification.objects.get(pk=self.pro_note.pk).is_read)

    def test_professional_cannot_see_or_change_patient_notifications(self):
        self.assertEqual(list(inbox.user_notifications(self.pro_user)), [self.pro_note])
        with self.assertRaises(Notification.DoesNotExist):
            inbox.mark_as_read(self.pro_user, self.patient_note.pk)
        inbox.mark_all_as_read(self.pro_user)
        self.assertFalse(Notification.objects.get(pk=self.patient_note.pk).is_read)

    def test_other_patient_sees_nothing(self):
        other = make_patient('other@example.com')
        self.assertFalse(inbox.user_notifications(other).exists())
        with self.assertRaises(Notification.DoesNotExist):
            inbox.mark_as_read(other, self.patient_note.pk)
        self.assertEqual(inbox.mark_all_as_read(other), 0)
        self.assertFalse(Notification.objects.get(pk=self.patient_note.pk).is_read)

    def test_inactive_user_sees_nothing(self):
        self.patient.is_active = False
        self.patient.save()
        self.assertFalse(inbox.user_notifications(self.patient).exists())

    def test_database_keeps_read_flag_and_time_consistent(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Notification.objects.filter(pk=self.patient_note.pk).update(is_read=True)


class CompletionTests(NotificationTestCase):
    def setUp(self):
        super().setUp()
        self.appt = self.book()
        appts.accept_appointment(self.pro_user, self.appt)

    def complete(self):
        with at_kampala(tomorrow(), 10, 30):
            appts.complete_appointment(self.pro_user, self.appt)

    def test_completion_notifies_patient_only(self):
        pro_before = self.types_for(self.pro_user)
        self.complete()
        note = Notification.objects.get(notification_type=Type.APPOINTMENT_COMPLETED)
        self.assertEqual(note.recipient, self.patient)
        self.assertEqual(note.appointment, self.appt)
        self.assertIn('Test User has marked your Dressing changes visit on', note.message)
        self.assertIn(f'{tomorrow():%d %b %Y}', note.message)
        self.assertEqual(self.types_for(self.pro_user), pro_before)

    def test_no_duplicates(self):
        self.complete()
        with at_kampala(tomorrow(), 10, 45), self.assertRaises(ValidationError):
            appts.complete_appointment(self.pro_user, self.appt)  # retried
        events.appointment_completed(self.appt)  # replayed
        self.assertEqual(Notification.objects.filter(notification_type=Type.APPOINTMENT_COMPLETED).count(), 1)

    def test_failed_completion_creates_nothing(self):
        other_pro = make_professional('other-pro@example.com', 'RN/2002', self.reviewer)
        with self.assertRaises(ValidationError):  # before the visit has started
            appts.complete_appointment(self.pro_user, self.appt)
        with at_kampala(tomorrow(), 10, 30), self.assertRaises(Appointment.DoesNotExist):
            appts.complete_appointment(other_pro.user, self.appt)
        pending = self.book(user=make_patient('p2@example.com'), slot=make_slot(self.pro, start=11, end=12))
        with at_kampala(tomorrow(), 11, 30), self.assertRaises(ValidationError):
            appts.complete_appointment(self.pro_user, pending)  # never accepted
        self.assertFalse(Notification.objects.filter(notification_type=Type.APPOINTMENT_COMPLETED).exists())

    def test_notification_failure_undoes_completion(self):
        with mock.patch('notifications.events.appointment_completed', side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.complete()
        self.assertEqual(Appointment.objects.get(pk=self.appt.pk).status, Status.ACCEPTED)


class AdminCancellationTests(NotificationTestCase):
    REASON = 'Professional suspended pending review of a complaint.'

    def setUp(self):
        super().setUp()
        self.appt = self.book()
        self.admin = User.objects.create_superuser('admin@example.com', None, first_name='A', last_name='B')
        self.client.force_login(self.admin)
        self.url = reverse('admin:appointments_appointment_change', args=[self.appt.pk])

    def post(self, status='cancelled', reason=REASON, **extra):
        data = {'address': self.appt.address, 'district': self.appt.district,
                'contact_number': self.appt.contact_number, 'notes': '',
                'status': status, 'cancellation_reason': reason, **extra}
        return self.client.post(self.url, data)

    def admin_notes(self):
        return Notification.objects.filter(notification_type=Type.CANCELLED_BY_ADMINISTRATOR)

    def test_notifies_both_parties_with_reason(self):
        self.assertEqual(self.post().status_code, 302)
        notes = self.admin_notes()
        self.assertEqual({n.recipient for n in notes}, {self.patient, self.pro_user})
        for note in notes:
            self.assertIn(self.REASON, note.message)
            self.assertEqual(note.appointment, self.appt)
        self.assertIn('with Test User', notes.get(recipient=self.patient).message)

    def test_accepted_appointment_too(self):
        appts.accept_appointment(self.pro_user, self.appt)
        self.assertEqual(self.post().status_code, 302)
        self.assertEqual(self.admin_notes().count(), 2)

    def test_no_duplicates(self):
        self.post()
        response = self.post(reason='Changed my mind about the reason')  # resubmitted
        self.assertContains(response, 'closed appointment cannot be edited')
        self.post(status='cancelled', reason=self.REASON)  # same form again
        events.appointment_cancelled_by_administrator(Appointment.objects.get(pk=self.appt.pk))  # replayed
        self.assertEqual(self.admin_notes().count(), 2)
        # One cancellation notification per person, whoever cancelled.
        self.assertEqual(
            Notification.objects.filter(event_key=f'appointment:{self.appt.pk}:cancelled').count(), 2,
        )

    def test_failed_cancellation_creates_nothing(self):
        self.assertContains(self.post(reason=''), 'Give a reason for cancelling')
        self.assertEqual(Appointment.objects.get(pk=self.appt.pk).status, Status.PENDING)
        appts.reject_appointment(self.pro_user, self.appt)
        self.assertContains(self.post(), 'closed appointment cannot be edited')  # already rejected
        self.assertEqual(Appointment.objects.get(pk=self.appt.pk).status, Status.REJECTED)
        self.assertFalse(self.admin_notes().exists())

    def test_notification_failure_undoes_cancellation(self):
        with mock.patch('notifications.events.appointment_cancelled_by_administrator',
                        side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.post()
        self.assertEqual(Appointment.objects.get(pk=self.appt.pk).status, Status.PENDING)
        self.assertFalse(self.admin_notes().exists())

    def test_other_admin_edits_send_nothing(self):
        before = Notification.objects.count()
        self.assertEqual(self.post(status='pending', reason='', address='Plot 15, Kigoowa Road').status_code, 302)
        self.assertEqual(Notification.objects.count(), before)

    def test_patient_and_professional_cancellations_unchanged(self):
        appts.cancel_appointment(self.patient, self.appt)
        self.assertFalse(self.admin_notes().exists())
        self.assertEqual(Notification.objects.get(event_key__endswith=':cancelled').notification_type,
                         Type.CANCELLED_BY_PATIENT)


class ReminderTests(NotificationTestCase):
    def setUp(self):
        super().setUp()
        self.appt = self.book()  # tomorrow 09:00-10:00
        appts.accept_appointment(self.pro_user, self.appt)

    def reminders(self):
        return Notification.objects.filter(notification_type=Type.APPOINTMENT_REMINDER)

    def test_reminds_both_once(self):
        with at_kampala(tomorrow() - timedelta(days=1), 12):
            self.assertEqual(events.send_appointment_reminders(), 2)
            self.assertEqual(events.send_appointment_reminders(), 0)  # rerun: no duplicates
        self.assertEqual({n.recipient for n in self.reminders()}, {self.patient, self.pro_user})

    def test_only_accepted_appointments_inside_the_window(self):
        pending = self.book(user=make_patient('p2@example.com'), slot=make_slot(self.pro, start=11, end=12))
        with at_kampala(tomorrow() - timedelta(days=2), 12):  # 45 hours before
            self.assertEqual(events.send_appointment_reminders(), 0)
        with at_kampala(tomorrow(), 9, 30):  # already started
            self.assertEqual(events.send_appointment_reminders(), 0)
        with at_kampala(tomorrow(), 8):
            events.send_appointment_reminders()
        self.assertFalse(self.reminders().filter(appointment=pending).exists())

    def test_different_lead_times_are_separate_reminders(self):
        with at_kampala(tomorrow(), 8):
            events.send_appointment_reminders(lead=timedelta(hours=24))
            events.send_appointment_reminders(lead=timedelta(hours=2))
        self.assertEqual(self.reminders().count(), 4)

    def test_command(self):
        out = StringIO()
        with at_kampala(tomorrow(), 7):
            call_command('send_appointment_reminders', '--hours', '3', stdout=out)
        self.assertIn('2 reminder notification(s) created', out.getvalue())


class ChannelTests(NotificationTestCase):
    """Extra channels (email/SMS later) run only after a successful commit."""

    def test_extra_channel_runs_after_commit_only(self):
        delivered = []

        class FakeChannel(channels.DeliveryChannel):
            name = 'fake'

            def deliver(self, notification):
                delivered.append(notification.notification_type)

        with mock.patch.object(channels, 'EXTRA_CHANNELS', [FakeChannel]):
            with self.captureOnCommitCallbacks(execute=True):
                with self.assertRaises(ValidationError):
                    appts.request_appointment(self.patient, professional=self.pro, slot=self.slot,
                                              service=service('Diabetes monitoring'))
            self.assertEqual(delivered, [])
            with self.captureOnCommitCallbacks(execute=True):
                self.book()
        self.assertEqual(sorted(delivered), [Type.APPOINTMENT_SUBMITTED, Type.NEW_APPOINTMENT_REQUEST])


class AdminTests(NotificationTestCase):
    def setUp(self):
        super().setUp()
        self.book()
        self.admin = User.objects.create_superuser('admin@example.com', None, first_name='A', last_name='B')
        self.client.force_login(self.admin)
        self.url = reverse('admin:notifications_notification_changelist')

    def test_changelist_and_filters(self):
        self.assertContains(self.client.get(self.url), 'New appointment request')
        for params in ({'notification_type__exact': Type.NEW_APPOINTMENT_REQUEST},
                       {'is_read__exact': '0'}, {'role': User.Role.PATIENT},
                       {'q': 'nurse@example.com'}, {'recipient__id__exact': self.patient.pk}):
            with self.subTest(params=params):
                self.assertEqual(self.client.get(self.url, params).status_code, 200)
        by_recipient = self.client.get(self.url, {'recipient__id__exact': self.patient.pk})
        self.assertContains(by_recipient, 'Appointment request submitted')
        self.assertNotContains(by_recipient, 'Please accept or reject')

    def test_read_only(self):
        note = Notification.objects.first()
        change = reverse('admin:notifications_notification_change', args=[note.pk])
        self.assertEqual(self.client.get(change).status_code, 200)
        self.assertEqual(self.client.get(reverse('admin:notifications_notification_add')).status_code, 403)
        delete = reverse('admin:notifications_notification_delete', args=[note.pk])
        self.assertEqual(self.client.get(delete).status_code, 403)
