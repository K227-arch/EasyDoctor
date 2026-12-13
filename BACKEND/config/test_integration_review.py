"""
End-to-end integration review, part 2 (continues config/test_integration.py).

Everything is done through HTTP requests and form submissions, as a browser
would. Models are used only to set up starting data that has no page of its
own (hospital affiliations are created by administrators in the Django admin)
and to read back what was stored. The clock is moved forward with
`travel()` where a rule depends on time (completing a visit, licence expiry).

  ProfessionalAppointmentTests   section 3: appointments
  NotificationTests              section 3: notifications (patients and professionals)
  AffiliationTests               section 3: hospital affiliations
  ProfileAndServiceTests         section 3: profile and services
  AdministratorWorkflowTests     section 4
  SecurityTests                  section 5
"""

from datetime import timedelta
from io import StringIO
from html.parser import HTMLParser
from unittest import mock

from django.contrib.admin.models import LogEntry
from django.contrib.messages import get_messages
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from appointments.models import Appointment, AppointmentStatus
from hospitals.models import ApprovalStatus, Hospital, HospitalAffiliation
from notifications.models import Notification, NotificationType
from professionals.models import ProfessionalProfile
from services.models import HomeCareService, ServiceCategory
from verification.models import OFFICIAL_PORTAL_URL, ProfessionalVerification, VerificationStatus

from .test_integration import PASSWORD, PATIENT_FORM, IntegrationTestCase, login_via_form

_real_now = timezone.now


def travel(days):
    """Move the site's clock forward by `days` (Kampala time is derived from it)."""
    return mock.patch('django.utils.timezone.now', return_value=_real_now() + timedelta(days=days))


def messages_of(response):
    return [str(m) for m in get_messages(response.wsgi_request)]


class _FormParser(HTMLParser):
    """Collects every <form>, its method and whether it carries a CSRF token."""

    def __init__(self):
        super().__init__()
        self.forms = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'form':
            self.forms.append({'method': (attrs.get('method') or 'get').lower(),
                               'action': attrs.get('action', ''), 'csrf': False})
        elif tag == 'input' and attrs.get('name') == 'csrfmiddlewaretoken' and self.forms:
            self.forms[-1]['csrf'] = True


class ScenarioTestCase(IntegrationTestCase):
    """
    A verified professional (two open slots) and a registered patient, both
    signed in on their own client, plus the administrator from the parent.
    """

    def setUp(self):
        super().setUp()
        self.pro_client = Client()
        self.profile, self.service = self.ready_professional(self.pro_client)
        self.slots = list(self.profile.availability_slots.order_by('start_time'))
        self.register_patient()
        self.patient = User.objects.get(email=PATIENT_FORM['email'])

    def request_visit(self, slot, client=None):
        client = client or self.client
        client.post(reverse('patients:request-appointment', args=[self.profile.pk]), {
            'service': self.service.pk, 'slot': slot.pk, 'address': 'Plot 4, Kira Road',
            'district': 'Kampala', 'contact_number': '0712 345 678', 'notes': 'Gate is green.',
        })
        return Appointment.objects.get(slot=slot, status=AppointmentStatus.PENDING)

    def pro_action(self, name, appointment, **data):
        return self.pro_client.post(reverse(f'professionals:{name}', args=[appointment.pk]), data, follow=True)

    def pro_tab(self, status):
        response = self.pro_client.get(reverse('professionals:appointments'), {'status': status})
        return response, [a.pk for a in response.context['appointments']]

    def status_of(self, appointment):
        appointment.refresh_from_db()
        return appointment.status


# -- 3. Professional appointments ----------------------------------------------------


class ProfessionalAppointmentTests(ScenarioTestCase):
    def test_requests_are_listed_under_their_status(self):
        first, second = (self.request_visit(slot) for slot in self.slots)
        response, listed = self.pro_tab('pending')
        self.assertEqual(listed, [first.pk, second.pk])  # soonest first
        tabs = {tab['value']: tab['count'] for tab in response.context['tabs']}
        self.assertEqual(tabs['pending'], 2)
        self.pro_action('accept-appointment', first)
        self.pro_action('reject-appointment', second)
        self.assertEqual(self.pro_tab('accepted')[1], [first.pk])
        self.assertEqual(self.pro_tab('rejected')[1], [second.pk])
        self.assertEqual(self.pro_tab('pending')[1], [])
        response, _ = self.pro_tab('accepted')
        self.assertContains(response, 'Amina Nakato')
        self.assertContains(response, '+256712345678')  # contact shown while the visit is open

    def test_accept_and_reject_notify_the_patient(self):
        first, second = (self.request_visit(slot) for slot in self.slots)
        response = self.pro_action('accept-appointment', first)
        self.assertContains(response, 'The patient has been notified.')
        self.pro_action('reject-appointment', second)
        received = {(n.notification_type, n.appointment_id) for n in Notification.objects.filter(recipient=self.patient)}
        self.assertIn((NotificationType.APPOINTMENT_ACCEPTED, first.pk), received)
        self.assertIn((NotificationType.APPOINTMENT_REJECTED, second.pk), received)
        page = self.client.get(reverse('patients:notifications'))
        self.assertContains(page, 'Appointment accepted')
        self.assertContains(page, 'Appointment request not accepted')

    def test_cancelling_needs_a_reason_which_both_sides_then_see(self):
        appointment = self.request_visit(self.slots[0])
        self.pro_action('accept-appointment', appointment)
        response = self.pro_action('cancel-appointment', appointment, reason='   ')
        self.assertIn('Give a reason for cancelling this appointment.', messages_of(response))
        self.assertEqual(self.status_of(appointment), AppointmentStatus.ACCEPTED)

        self.pro_action('cancel-appointment', appointment, reason='Called to an emergency.')
        appointment.refresh_from_db()
        self.assertEqual((appointment.status, appointment.cancelled_by, appointment.cancellation_reason),
                         ('cancelled', 'professional', 'Called to an emergency.'))
        self.assertIsNotNone(appointment.cancelled_at)
        self.assertContains(self.pro_tab('cancelled')[0], 'Reason: Called to an emergency.')
        patient_list = self.client.get(reverse('patients:appointments'), {'status': 'cancelled'})
        self.assertContains(patient_list, 'Cancelled by healthcare professional')
        self.assertContains(patient_list, 'Reason: Called to an emergency.')
        self.assertTrue(Notification.objects.filter(
            recipient=self.patient, notification_type=NotificationType.CANCELLED_BY_PROFESSIONAL).exists())

    def test_pending_requests_are_declined_not_cancelled(self):
        appointment = self.request_visit(self.slots[0])
        response = self.pro_action('cancel-appointment', appointment, reason='Busy.')
        self.assertTrue(any('cannot be' in m for m in messages_of(response)))
        self.assertEqual(self.status_of(appointment), AppointmentStatus.PENDING)

    def test_completing_only_after_the_visit_starts_then_locked(self):
        appointment = self.request_visit(self.slots[0])
        self.pro_action('accept-appointment', appointment)
        # Before the visit: no Complete button, and a forced POST is refused.
        response, _ = self.pro_tab('accepted')
        self.assertNotContains(response, reverse('professionals:complete-appointment', args=[appointment.pk]))
        response = self.pro_action('complete-appointment', appointment)
        self.assertTrue(any('once its visit time has started' in m for m in messages_of(response)))
        self.assertEqual(self.status_of(appointment), AppointmentStatus.ACCEPTED)

        with travel(days=3):
            response, _ = self.pro_tab('accepted')
            self.assertContains(response, reverse('professionals:complete-appointment', args=[appointment.pk]))
            self.pro_action('complete-appointment', appointment)
            self.assertEqual(self.status_of(appointment), AppointmentStatus.COMPLETED)
            self.assertTrue(Notification.objects.filter(
                recipient=self.patient, notification_type=NotificationType.APPOINTMENT_COMPLETED).exists())

            # A completed visit cannot be changed or cancelled by anyone.
            self.pro_action('cancel-appointment', appointment, reason='Mistake.')
            self.pro_action('accept-appointment', appointment)
            self.client.post(reverse('patients:cancel-appointment', args=[appointment.pk]), {'reason': 'x'})
            self.admin_client.post(reverse('administration:appointment-cancel', args=[appointment.pk]),
                                   {'reason': 'x'})
            appointment.refresh_from_db()
            self.assertEqual((appointment.status, appointment.cancellation_reason), ('completed', ''))
            response, listed = self.pro_tab('completed')
            self.assertEqual(listed, [appointment.pk])
            self.assertNotContains(response, 'Cancel appointment')

    def test_rejected_and_cancelled_appointments_cannot_be_reopened(self):
        rejected, cancelled = (self.request_visit(slot) for slot in self.slots)
        self.pro_action('reject-appointment', rejected)
        self.client.post(reverse('patients:cancel-appointment', args=[cancelled.pk]), {'reason': ''})
        for appointment, status in ((rejected, 'rejected'), (cancelled, 'cancelled')):
            for action in ('accept-appointment', 'complete-appointment', 'reject-appointment'):
                with self.subTest(status=status, action=action):
                    self.pro_action(action, appointment)
                    self.assertEqual(self.status_of(appointment), status)

    def test_history_stays_accessible(self):
        first, second = (self.request_visit(slot) for slot in self.slots)
        self.pro_action('reject-appointment', first)
        self.client.post(reverse('patients:cancel-appointment', args=[second.pk]), {'reason': 'Feeling better.'})
        self.assertEqual(self.pro_tab('rejected')[1], [first.pk])
        self.assertEqual(self.pro_tab('cancelled')[1], [second.pk])
        all_mine = self.client.get(reverse('patients:appointments')).context['appointments']
        self.assertEqual({a.pk for a in all_mine}, {first.pk, second.pk})
        history = self.pro_client.get(reverse('professionals:availability'), {'show': 'history'})
        self.assertEqual(len(history.context['page'].object_list), 2)
        self.assertEqual(Appointment.objects.count(), 2)  # nothing is deleted


# -- 3. Notifications -------------------------------------------------------------------


class NotificationTests(ScenarioTestCase):
    def setUp(self):
        super().setUp()
        self.appointment = self.request_visit(self.slots[0])
        self.pro_action('accept-appointment', self.appointment)

    def test_view_and_mark_read_for_both_roles(self):
        for client, user, prefix in ((self.client, self.patient, 'patients'),
                                     (self.pro_client, self.profile.user, 'professionals')):
            with self.subTest(role=prefix):
                page = client.get(reverse(f'{prefix}:notifications'))
                mine = Notification.objects.filter(recipient=user)
                self.assertEqual([n.pk for n in page.context['page']], [n.pk for n in mine.order_by('-created_at', '-pk')])
                self.assertEqual(page.context['unread_notifications'], mine.count())
                one = mine.first()
                client.post(reverse(f'{prefix}:notification-read', args=[one.pk]))
                one.refresh_from_db()
                self.assertTrue(one.is_read and one.read_at)
                unread = client.get(reverse(f'{prefix}:notifications'), {'show': 'unread'})
                self.assertNotIn(one.pk, [n.pk for n in unread.context['page']])
                still_unread = mine.filter(is_read=False).count()
                response = client.post(reverse(f'{prefix}:notifications-read-all'), follow=True)
                self.assertFalse(mine.filter(is_read=False).exists())
                if still_unread:
                    self.assertIn(f'{still_unread} notification', ' '.join(messages_of(response)))

    def test_cannot_read_or_mark_someone_elses_notifications(self):
        pro_note = Notification.objects.filter(recipient=self.profile.user).first()
        patient_note = Notification.objects.filter(recipient=self.patient).first()
        self.assertEqual(self.client.post(reverse('patients:notification-read', args=[pro_note.pk])).status_code, 404)
        other = Client()
        self.register_patient(other, email='other@example.com')
        self.assertEqual(other.post(reverse('patients:notification-read', args=[patient_note.pk])).status_code, 404)
        self.assertNotContains(other.get(reverse('patients:notifications')), patient_note.message)
        other.post(reverse('patients:notifications-read-all'))
        for note in (pro_note, patient_note):
            note.refresh_from_db()
            self.assertFalse(note.is_read)
        # Patients cannot use the professional notification URLs at all.
        self.assertEqual(self.client.post(reverse('professionals:notification-read', args=[pro_note.pk])).status_code, 403)

    def test_notification_links_lead_to_the_appointment(self):
        pro_page = self.pro_client.get(reverse('professionals:notifications'))
        link = f"{reverse('professionals:appointments')}?status=accepted"
        self.assertContains(pro_page, link)
        self.assertIn(self.appointment.pk, [a.pk for a in self.pro_client.get(link).context['appointments']])
        patient_page = self.client.get(reverse('patients:notifications'))
        self.assertContains(patient_page, f'href="{reverse("patients:appointments")}"')


# -- 3. Hospital affiliations -----------------------------------------------------------


class AffiliationTests(ScenarioTestCase):
    def make_affiliation(self, name, hospital_status, position='Ward Nurse'):
        hospital = Hospital.objects.create(
            name=name, facility_type=Hospital.FacilityType.CLINIC, email='h@example.com',
            phone_number='+256414123456', district='Kampala', address='Hill Road', status=hospital_status,
        )
        return HospitalAffiliation.objects.create(
            hospital=hospital, professional=self.profile, position=position, start_date=timezone.localdate(),
        )

    def test_statuses_display_and_follow_administrator_decisions(self):
        approved = self.make_affiliation('Approved Clinic', ApprovalStatus.APPROVED)
        rejected = self.make_affiliation('Rejected Clinic', ApprovalStatus.APPROVED)
        pending = self.make_affiliation('Pending Clinic', ApprovalStatus.APPROVED)
        for affiliation, action in ((approved, 'approve'), (rejected, 'reject')):
            self.admin_client.post(reverse('administration:affiliation-review', args=[affiliation.pk]),
                                   {'action': action})
        page = self.pro_client.get(reverse('professionals:affiliations'))
        self.assertEqual(
            {a.hospital.name: a.get_status_display() for a in page.context['affiliations']},
            {'Approved Clinic': 'Approved', 'Rejected Clinic': 'Rejected', 'Pending Clinic': 'Pending',
             # approved in setUp (ready_professional), which makes the professional bookable
             'Test General Hospital': 'Approved'},
        )
        for word in ('Approved', 'Rejected', 'Pending'):
            self.assertContains(page, f'>{word}</span>')
        # Patients see only the approved affiliations.
        detail = self.client.get(reverse('patients:professional-detail', args=[self.profile.pk]))
        self.assertContains(detail, 'Approved Clinic')
        self.assertNotContains(detail, 'Rejected Clinic')
        self.assertNotContains(detail, 'Pending Clinic')
        self.assertEqual(pending.status, ApprovalStatus.PENDING)

    def test_professional_requests_and_only_an_administrator_decides(self):
        url = reverse('professionals:affiliations')
        page = self.pro_client.get(url)
        parser = _FormParser()
        parser.feed(page.content.decode())
        posts = [f for f in parser.forms if f['method'] == 'post' and 'logout' not in f['action']]
        self.assertEqual(len(posts), 1)  # the request form
        self.assertTrue(posts[0]['csrf'])
        self.assertContains(page, 'name="hospital"')
        self.assertNotContains(page, 'name="status"')
        self.assertContains(page, 'You cannot approve your own affiliation.')

        clinic = Hospital.objects.create(
            name='Kira Clinic', facility_type=Hospital.FacilityType.CLINIC, email='k@example.com',
            phone_number='+256414123456', district='Kampala', address='Kira Road',
            status=ApprovalStatus.APPROVED,
        )
        response = self.pro_client.post(url, {
            'hospital': clinic.pk, 'position': 'Ward Nurse', 'department': 'Outpatients',
            'start_date': '2023-05-01', 'status': 'approved',
        }, follow=True)
        self.assertContains(response, 'Your affiliation request with Kira Clinic was sent.')
        affiliation = HospitalAffiliation.objects.get(hospital=clinic)
        self.assertEqual((affiliation.professional, affiliation.status), (self.profile, ApprovalStatus.PENDING))

        review = reverse('administration:affiliation-review', args=[affiliation.pk])
        self.assertEqual(self.pro_client.post(review, {'action': 'approve'}).status_code, 403)
        affiliation.refresh_from_db()
        self.assertEqual(affiliation.status, ApprovalStatus.PENDING)

        self.admin_client.post(review, {'action': 'approve'})
        affiliation.refresh_from_db()
        self.assertEqual(affiliation.status, ApprovalStatus.APPROVED)
        entry = LogEntry.objects.filter(object_id=str(affiliation.pk)).get()
        self.assertEqual((entry.user, entry.change_message), (self.admin, 'Approved affiliation request.'))

    def test_affiliation_needed_for_new_bookings_but_existing_appointments_stand(self):
        accepted = self.request_visit(self.slots[0])
        self.pro_action('accept-appointment', accepted)
        self.assertEqual(self.status_of(accepted), AppointmentStatus.ACCEPTED)

        # The only approved affiliation is later rejected by an administrator.
        affiliation = self.profile.hospital_affiliations.get(status=ApprovalStatus.APPROVED)
        self.admin_client.post(reverse('administration:affiliation-review', args=[affiliation.pk]),
                               {'action': 'reject'})
        page = self.pro_client.get(reverse('professionals:affiliations'))
        self.assertContains(page, 'You can send a new request for this hospital.')

        # No longer discoverable, and no new requests are accepted...
        self.assertEqual(
            self.client.get(reverse('patients:professional-detail', args=[self.profile.pk])).status_code, 404,
        )
        self.client.post(reverse('patients:request-appointment', args=[self.profile.pk]), {
            'service': self.service.pk, 'slot': self.slots[1].pk, 'address': 'Plot 4, Kira Road',
            'district': 'Kampala', 'contact_number': '0712 345 678',
        })
        self.assertFalse(Appointment.objects.filter(slot=self.slots[1]).exists())

        # ...but the existing appointment is not invalidated: it is still
        # accepted, visible to both sides, and can be completed later.
        self.assertEqual(self.status_of(accepted), AppointmentStatus.ACCEPTED)
        self.assertIn(accepted.pk, self.pro_tab('accepted')[1])
        with travel(days=3):
            self.pro_action('complete-appointment', accepted)
            self.assertEqual(self.status_of(accepted), AppointmentStatus.COMPLETED)
        self.assertEqual(self.profile.practice_type, '')  # never collected, never consulted


# -- 3. Profile and services -----------------------------------------------------------


class ProfileAndServiceTests(ScenarioTestCase):
    def test_profile_shows_registration_details_read_only(self):
        page = self.pro_client.get(reverse('professionals:profile'))
        self.assertContains(page, 'UNMC/12345')
        self.assertContains(page, 'Diploma in Nursing')
        form = page.context['profile_form']
        for protected in ('registration_number', 'professional_council', 'professional_title'):
            self.assertNotIn(protected, form.fields)
        self.assertNotIn('email', page.context['contact_form'].fields)
        self.assertNotIn('role', page.context['contact_form'].fields)

    def test_only_active_catalogue_services_are_offered(self):
        injections = ServiceCategory.objects.get(name='Injections')
        self.admin_client.post(reverse('administration:category-set-active', args=[injections.pk]), {'active': '0'})
        page = self.pro_client.get(reverse('professionals:services'))
        offered = {s.pk for c in page.context['categories'] for s in c['services']}
        self.assertFalse(offered & set(injections.services.values_list('pk', flat=True)))
        self.assertEqual(offered, set(HomeCareService.objects.selectable().values_list('pk', flat=True)))
        hidden = injections.services.first()
        response = self.pro_client.post(reverse('professionals:services'), {'services': [self.service.pk, hidden.pk]})
        self.assertIn('services', response.context['form'].errors)
        self.assertFalse(self.profile.service_assignments.filter(service=hidden).exists())


# -- 4. Administrator workflows ------------------------------------------------------------


class EmptyDatabaseTests(IntegrationTestCase):
    """Only the administrator exists: no patients, professionals, hospitals or appointments."""

    def test_dashboard_reports_and_lists_handle_no_records(self):
        stats = self.admin_client.get(reverse('administration:dashboard')).context['stats']
        self.assertEqual(set(stats.values()), {0})
        report = self.admin_client.get(reverse('administration:reports'))
        self.assertEqual(report.status_code, 200)
        self.assertContains(report, 'No records yet.')
        self.assertEqual(report.context['report']['total_appointments'], 0)
        for name, text in (
            ('administration:appointments', 'No appointments match these filters.'),
            ('administration:hospitals', 'No hospitals match these filters.'),
            ('administration:affiliations', 'No affiliation requests here.'),
            ('administration:verifications', 'No verification records here.'),
            ('administration:notifications', 'No notifications match these filters.'),
        ):
            with self.subTest(page=name):
                self.assertContains(self.admin_client.get(reverse(name)), text)



class AdministratorWorkflowTests(ScenarioTestCase):
    def test_dashboard_and_reports_match_the_database(self):
        first, second = (self.request_visit(slot) for slot in self.slots)
        self.pro_action('accept-appointment', first)
        self.pro_action('reject-appointment', second)
        Hospital.objects.create(name='H1', facility_type='clinic', email='a@example.com',
                                phone_number='+256414123456', district='Kampala', address='A')
        stats = self.admin_client.get(reverse('administration:dashboard')).context['stats']
        self.assertEqual(stats['patients'], User.objects.filter(role='patient').count())
        self.assertEqual(stats['professionals'], User.objects.filter(role='healthcare_professional').count())
        self.assertEqual(stats['verified_professionals'], 1)
        self.assertEqual(stats['awaiting_verification'], 0)
        self.assertEqual(stats['pending_hospitals'], 1)
        self.assertEqual(stats['approved_hospitals'], 1)  # the professional's hospital (setUp)
        self.assertEqual(stats['appointments'], 2)
        self.assertEqual((stats['pending_appointments'], stats['completed_appointments']), (0, 0))
        report = self.admin_client.get(reverse('administration:reports')).context['report']
        by_status = {row['key']: row['value'] for row in report['appointment_statuses']}
        for status in AppointmentStatus.values:
            self.assertEqual(by_status[status], Appointment.objects.filter(status=status).count())

    def test_verification_statuses_and_notes(self):
        pro = Client()
        self.register_professional(pro, email='new@example.com', registration_number='UNMC/777')
        profile = ProfessionalProfile.objects.get(user__email='new@example.com')
        record = profile.verification_records.get()
        url = reverse('administration:verification-detail', args=[record.pk])

        # Pending: nothing verifies automatically, even as time passes.
        with travel(days=10):  # within the two-week login session
            call_command('expire_verifications', stdout=StringIO())
            self.assertEqual(pro.get(reverse('professionals:dashboard')).context['verification'].status, 'pending')
        self.assertEqual(ProfessionalVerification.objects.filter(professional=profile).get().status, 'pending')
        self.assertContains(self.admin_client.get(reverse('administration:verifications')), 'UNMC/777')

        # Under review
        self.admin_client.post(url, {'status': 'under_review', 'notes': 'Secret: portal slow today.'})
        state = pro.get(reverse('professionals:dashboard')).context['verification']
        self.assertEqual((state.status, state.under_review), ('pending', True))
        self.assertContains(self.admin_client.get(url), 'Under Review')

        # Verified with a licence ending tomorrow, then Expired
        self.admin_client.post(url, {'status': 'verified', 'source_reference': OFFICIAL_PORTAL_URL,
                                     'notes': 'Secret: matched on portal.',
                                     'licence_expiry_date': (timezone.localdate() + timedelta(days=1)).isoformat()})
        self.assertEqual(pro.get(reverse('professionals:dashboard')).context['verification'].status, 'verified')
        with travel(days=3):
            call_command('expire_verifications', stdout=StringIO())
            state = pro.get(reverse('professionals:dashboard')).context['verification']
            self.assertEqual((state.status, state.recheck_pending), ('expired', True))
            expired_tab = self.admin_client.get(reverse('administration:verifications'), {'tab': 'expired'})
            self.assertEqual([r.pk for r in expired_tab.context['page_obj']], [record.pk])

        # Rejected (on the new check opened by the expiry)
        new = profile.verification_records.get(status='pending')
        self.admin_client.post(reverse('administration:verification-detail', args=[new.pk]), {
            'status': 'rejected', 'source_reference': OFFICIAL_PORTAL_URL, 'notes': 'Secret: name mismatch.'})
        self.assertEqual(pro.get(reverse('professionals:dashboard')).context['verification'].status, 'rejected')

        # Internal notes never reach the professional's pages
        for page in ('dashboard', 'profile', 'appointments', 'notifications'):
            with self.subTest(page=page):
                self.assertNotContains(pro.get(reverse(f'professionals:{page}')), 'Secret:')
        self.assertContains(self.admin_client.get(url), 'Secret: matched on portal.')

    def test_hospital_approval_and_professional_verification_stay_separate(self):
        pro = Client()
        self.register_professional(pro, email='new@example.com', registration_number='UNMC/778')
        profile = ProfessionalProfile.objects.get(user__email='new@example.com')
        hospital = Hospital.objects.create(name='Kira Clinic', facility_type='clinic', email='k@example.com',
                                           phone_number='+256414123456', district='Kampala', address='Kira')
        affiliation = HospitalAffiliation.objects.create(hospital=hospital, professional=profile,
                                                         position='Nurse', start_date=timezone.localdate())
        response = self.admin_client.post(reverse('administration:affiliation-review', args=[affiliation.pk]),
                                          {'action': 'approve'}, follow=True)
        self.assertTrue(any('only be approved once its hospital is approved' in m for m in messages_of(response)))
        self.admin_client.post(reverse('administration:hospital-review', args=[hospital.pk]), {'action': 'approve'})
        self.admin_client.post(reverse('administration:affiliation-review', args=[affiliation.pk]), {'action': 'approve'})
        affiliation.refresh_from_db()
        self.assertEqual(affiliation.status, ApprovalStatus.APPROVED)
        # Neither approval verified the professional.
        self.assertEqual(pro.get(reverse('professionals:dashboard')).context['verification'].status, 'pending')
        # And verifying a professional does not approve hospitals.
        other_hospital = Hospital.objects.create(name='Other', facility_type='clinic', email='o@example.com',
                                                 phone_number='+256414123456', district='Kampala', address='O')
        self.admin_verifies(profile)
        other_hospital.refresh_from_db()
        self.assertEqual(other_hospital.status, ApprovalStatus.PENDING)
        # Reject flow
        self.admin_client.post(reverse('administration:hospital-review', args=[other_hospital.pk]), {'action': 'reject'})
        other_hospital.refresh_from_db()
        self.assertEqual(other_hospital.status, ApprovalStatus.REJECTED)

    def test_administrator_cancellation_history_and_notifications(self):
        appointment = self.request_visit(self.slots[0])
        self.pro_action('accept-appointment', appointment)
        url = reverse('administration:appointment-cancel', args=[appointment.pk])
        response = self.admin_client.post(url, {'reason': ''}, follow=True)
        self.assertIn('Give a reason for cancelling this appointment.', messages_of(response))
        self.admin_client.post(url, {'reason': 'Duplicate booking reported by patient.'})
        appointment.refresh_from_db()
        self.assertEqual((appointment.status, appointment.cancelled_by), ('cancelled', 'administrator'))
        for client, user in ((self.client, self.patient), (self.pro_client, self.profile.user)):
            note = Notification.objects.get(recipient=user, notification_type=NotificationType.CANCELLED_BY_ADMINISTRATOR)
            self.assertIn('Duplicate booking reported by patient.', note.message)
        detail = self.admin_client.get(reverse('administration:appointment-detail', args=[appointment.pk]))
        self.assertContains(detail, 'Ada Admin')
        self.assertContains(detail, 'Duplicate booking reported by patient.')
        # Filter finds it; it cannot be reopened.
        listed = self.admin_client.get(reverse('administration:appointments'), {'status': 'cancelled', 'patient': 'amina'})
        self.assertEqual([a.pk for a in listed.context['page_obj']], [appointment.pk])
        self.pro_action('accept-appointment', appointment)
        self.admin_client.post(url, {'reason': 'Again.'})
        appointment.refresh_from_db()
        self.assertEqual((appointment.status, appointment.cancellation_reason),
                         ('cancelled', 'Duplicate booking reported by patient.'))

    def test_user_management_actions(self):
        detail = self.admin_client.get(reverse('administration:user-detail', args=[self.patient.pk]))
        self.assertContains(detail, 'Deactivate account')
        self.assertNotContains(detail, self.patient.password)
        self.admin_client.post(reverse('administration:user-set-active', args=[self.patient.pk]), {'active': '0'})
        response = login_via_form(Client(), PATIENT_FORM['email'])
        self.assertEqual(response.redirect_chain, [])  # login refused
        self.assertNotEqual(self.client.get(reverse('patients:dashboard')).status_code, 200)  # existing session ends
        self.admin_client.post(reverse('administration:user-set-active', args=[self.patient.pk]), {'active': '1'})
        response = login_via_form(Client(), PATIENT_FORM['email'])
        self.assertEqual(response.redirect_chain[-1][0], reverse('patients:dashboard'))

    def test_service_catalogue_management(self):
        before = ServiceCategory.objects.count()
        self.assertEqual(self.admin_client.post(reverse('administration:services'), {'name': 'Dup'}).status_code, 405)
        self.assertEqual(ServiceCategory.objects.count(), before)
        self.admin_client.post(reverse('administration:service-set-active', args=[self.service.pk]), {'active': '0'})
        # A deactivated service is not offered, cannot be chosen, and its professional is no longer bookable for it.
        page = self.pro_client.get(reverse('professionals:services'))
        self.assertNotIn(self.service.pk, {s.pk for c in page.context['categories'] for s in c['services']})
        self.assertEqual(list(self.client.get(reverse('patients:professionals')).context['page'].object_list), [])
        self.admin_client.post(reverse('administration:service-set-active', args=[self.service.pk]), {'active': '1'})
        self.assertEqual(ServiceCategory.objects.count(), before)

    def test_activity_history_records_administrator_action_and_time(self):
        hospital = Hospital.objects.create(name='Logged Clinic', facility_type='clinic', email='l@example.com',
                                           phone_number='+256414123456', district='Kampala', address='L')
        before = timezone.now()
        self.admin_client.post(reverse('administration:hospital-review', args=[hospital.pk]), {'action': 'approve'})
        entry = LogEntry.objects.get(object_id=str(hospital.pk), content_type__model='hospital')
        self.assertEqual(entry.user, self.admin)
        self.assertEqual(entry.get_change_message(), 'Approved hospital registration.')
        self.assertGreaterEqual(entry.action_time, before)
        page = self.admin_client.get(reverse('administration:hospital-detail', args=[hospital.pk]))
        self.assertContains(page, 'Approved hospital registration.')
        self.assertContains(page, 'Ada Admin')
        self.assertContains(page, entry.action_time.astimezone(timezone.get_current_timezone()).strftime('%H:%M'))
        # Ordinary users cannot reach activity records anywhere.
        for client in (self.client, self.pro_client):
            self.assertEqual(client.get(reverse('administration:hospital-detail', args=[hospital.pk])).status_code, 403)
            response = client.get('/admin/admin/logentry/')
            self.assertEqual(response.status_code, 302)  # sent to the admin login page
            self.assertIn('/admin/login/', response['Location'])

    def test_notification_overview_is_read_only(self):
        self.request_visit(self.slots[0])
        before = list(Notification.objects.values_list('pk', 'is_read', 'read_at'))
        page = self.admin_client.get(reverse('administration:notifications'))
        self.assertEqual(len(page.context['page_obj']), len(before))
        self.assertEqual(self.admin_client.post(reverse('administration:notifications')).status_code, 405)
        note = Notification.objects.filter(recipient=self.patient).first()
        for url in (reverse('patients:notification-read', args=[note.pk]), reverse('patients:notifications-read-all'),
                    reverse('professionals:notifications-read-all')):
            self.assertEqual(self.admin_client.post(url).status_code, 403)
        self.assertEqual(self.admin_client.get(reverse('patients:notifications')).status_code, 403)
        self.assertEqual(list(Notification.objects.values_list('pk', 'is_read', 'read_at')), before)


# -- 5. Cross-role and security ---------------------------------------------------------------


class SecurityTests(ScenarioTestCase):
    def setUp(self):
        super().setUp()
        self.appointment = self.request_visit(self.slots[0])
        self.note = Notification.objects.filter(recipient=self.patient).first()
        self.pro_note = Notification.objects.filter(recipient=self.profile.user).first()
        self.hospital = Hospital.objects.create(name='Sec Clinic', facility_type='clinic', email='s@example.com',
                                                phone_number='+256414123456', district='Kampala', address='S')
        self.affiliation = HospitalAffiliation.objects.create(
            hospital=self.hospital, professional=self.profile, position='Nurse', start_date=timezone.localdate())
        a, s, n = self.appointment.pk, self.slots[1].pk, self.note.pk
        self.posts = {
            'patient': [('patients:request-appointment', [self.profile.pk]), ('patients:cancel-appointment', [a]),
                        ('patients:notification-read', [n]), ('patients:notifications-read-all', []),
                        ('patients:profile', []), ('patients:change-password', [])],
            'professional': [('professionals:accept-appointment', [a]), ('professionals:reject-appointment', [a]),
                             ('professionals:cancel-appointment', [a]), ('professionals:complete-appointment', [a]),
                             ('professionals:remove-service', [self.service.pk]), ('professionals:services', []),
                             ('professionals:availability', []), ('professionals:edit-slot', [s]),
                             ('professionals:toggle-slot', [s]), ('professionals:remove-slot', [s]),
                             ('professionals:profile', []), ('professionals:notification-read', [self.pro_note.pk]),
                             ('professionals:notifications-read-all', [])],
            'administrator': [('administration:user-set-active', [self.patient.pk]),
                              ('administration:verification-new-check', [self.profile.pk]),
                              ('administration:hospital-review', [self.hospital.pk]),
                              ('administration:affiliation-review', [self.affiliation.pk]),
                              ('administration:category-set-active', [self.service.category_id]),
                              ('administration:service-set-active', [self.service.pk]),
                              ('administration:appointment-cancel', [a])],
        }
        self.clients = {'patient': self.client, 'professional': self.pro_client, 'administrator': self.admin_client}

    def snapshot(self):
        return (
            list(Appointment.objects.values_list('pk', 'status')),
            list(Notification.objects.values_list('pk', 'is_read')),
            list(User.objects.values_list('pk', 'is_active', 'first_name')),
            list(Hospital.objects.values_list('pk', 'status')),
            list(HospitalAffiliation.objects.values_list('pk', 'status')),
            list(HomeCareService.objects.values_list('pk', 'is_active')),
            list(ServiceCategory.objects.values_list('pk', 'is_active')),
            list(self.profile.availability_slots.values_list('pk', 'is_available', 'start_time')),
            list(self.profile.service_assignments.values_list('pk', flat=True)),
            ProfessionalVerification.objects.count(),
        )

    def test_direct_url_access_by_other_roles_is_refused(self):
        before = self.snapshot()
        data = {'action': 'approve', 'active': '0', 'reason': 'x', 'first_name': 'Hacked',
                'services': [], 'date': '2030-01-01', 'start_time': '09:00', 'end_time': '10:00'}
        for owner, urls in self.posts.items():
            for role, client in self.clients.items():
                if role == owner:
                    continue
                for name, args in urls:
                    with self.subTest(owner=owner, role=role, url=name):
                        self.assertEqual(client.post(reverse(name, args=args), data).status_code, 403)
        anonymous = Client()
        for urls in self.posts.values():
            for name, args in urls:
                with self.subTest(anonymous=name):
                    self.assertEqual(anonymous.post(reverse(name, args=args), data).status_code, 302)
        self.assertEqual(self.snapshot(), before)

    def test_actions_are_post_only(self):
        for role, urls in self.posts.items():
            for name, args in urls:
                if name.endswith(('profile', 'services', 'availability', 'edit-slot', 'change-password',
                                  'request-appointment')):
                    continue  # these are pages with a form (GET shows the form)
                with self.subTest(url=name):
                    self.assertEqual(self.clients[role].get(reverse(name, args=args)).status_code, 405)

    def test_csrf_is_enforced(self):
        before = self.snapshot()
        for role, urls in self.posts.items():
            client = Client(enforce_csrf_checks=True)
            client.force_login({'patient': self.patient, 'professional': self.profile.user,
                                'administrator': self.admin}[role])
            for name, args in urls:
                with self.subTest(url=name):
                    self.assertEqual(client.post(reverse(name, args=args), {'action': 'approve'}).status_code, 403)
        csrf_client = Client(enforce_csrf_checks=True)
        for name in ('accounts:login', 'accounts:register-patient', 'accounts:logout'):
            self.assertEqual(csrf_client.post(reverse(name), {}).status_code, 403)
        self.assertEqual(self.snapshot(), before)

    def test_every_post_form_carries_a_csrf_token(self):
        pages = {
            'patient': ['patients:dashboard', 'patients:appointments', 'patients:notifications', 'patients:profile',
                        'patients:change-password'],
            'professional': ['professionals:dashboard', 'professionals:appointments', 'professionals:availability',
                             'professionals:services', 'professionals:notifications', 'professionals:profile'],
            'administrator': ['administration:users', 'administration:services', 'administration:affiliations'],
        }
        extra = [(self.admin_client, reverse('administration:appointment-detail', args=[self.appointment.pk])),
                 (self.admin_client, reverse('administration:user-detail', args=[self.patient.pk])),
                 (self.admin_client, reverse('administration:hospital-detail', args=[self.hospital.pk])),
                 (self.client, reverse('patients:request-appointment', args=[self.profile.pk])),
                 (Client(), reverse('accounts:login')), (Client(), reverse('accounts:register-patient'))]
        targets = [(self.clients[r], reverse(n)) for r, names in pages.items() for n in names] + extra
        for client, url in targets:
            parser = _FormParser()
            parser.feed(client.get(url).content.decode())
            posts = [f for f in parser.forms if f['method'] == 'post']
            with self.subTest(url=url):
                self.assertTrue(posts, 'expected at least one POST form')
                self.assertTrue(all(f['csrf'] for f in posts), f'POST form without CSRF token on {url}')

    def test_invalid_submissions_show_useful_messages(self):
        bad_register = self.register_patient(Client(), email=PATIENT_FORM['email'], password2='different-Pass-1')
        self.assertContains(bad_register, 'An account with this email address already exists.')
        self.assertContains(bad_register, 'password fields didn')
        bad_login = Client().post(reverse('accounts:login'), {'username': PATIENT_FORM['email'], 'password': 'nope'})
        self.assertContains(bad_login, 'The email address or password is incorrect.')
        request = self.client.post(reverse('patients:request-appointment', args=[self.profile.pk]),
                                   {'service': self.service.pk, 'address': '', 'district': 'Kampala',
                                    'contact_number': 'abc'})
        self.assertIn('slot', request.context['form'].errors)
        self.assertIn('address', request.context['form'].errors)
        # The phone number is checked once the other fields are valid (by the booking itself).
        request = self.client.post(reverse('patients:request-appointment', args=[self.profile.pk]),
                                   {'service': self.service.pk, 'slot': self.slots[1].pk, 'address': 'Plot 4',
                                    'district': 'Kampala', 'contact_number': 'abc'})
        self.assertIn('contact_number', request.context['form'].errors)
        self.assertContains(request, 'international format')
        slot = self.pro_client.post(reverse('professionals:availability'),
                                    {'date': self.slots[0].date.isoformat(), 'start_time': '15:00', 'end_time': '14:00'})
        self.assertContains(slot, 'The end time must be later than the start time.')
        pro = Client()
        self.register_professional(pro, email='v@example.com', registration_number='UNMC/900')
        pending = ProfessionalVerification.objects.get(professional__user__email='v@example.com')
        verdict = self.admin_client.post(reverse('administration:verification-detail', args=[pending.pk]),
                                         {'status': 'rejected'})
        self.assertContains(verdict, 'Explain why the verification was rejected.')
        self.assertContains(verdict, 'Record the source you checked.')

    def test_destructive_actions_ask_for_confirmation(self):
        self.pro_action('accept-appointment', self.appointment)
        self.assertContains(self.client.get(reverse('patients:appointments')), 'Cancel this appointment?')
        self.assertContains(self.pro_client.get(reverse('professionals:appointments'), {'status': 'accepted'}),
                            'Cancel this appointment?')
        admin_pages = {
            reverse('administration:appointment-detail', args=[self.appointment.pk]): 'Cancel this appointment? This cannot be undone.',
            reverse('administration:user-detail', args=[self.patient.pk]): 'Deactivate this account?',
            reverse('administration:hospital-detail', args=[self.hospital.pk]): 'Reject this hospital?',
            reverse('administration:services'): 'Deactivate Elderly Care and Routine Checkups?',
        }
        for url, question in admin_pages.items():
            with self.subTest(url=url):
                self.assertContains(self.admin_client.get(url), f'data-confirm="{question}')

    def test_no_sensitive_information_in_pages(self):
        self.pro_action('reject-appointment', self.appointment)  # closed: contact details are hidden again
        pages = [(self.client, reverse(n)) for n in ('patients:dashboard', 'patients:appointments', 'patients:profile',
                                                      'patients:notifications')]
        pages += [(self.pro_client, reverse(n)) for n in ('professionals:dashboard', 'professionals:profile')]
        pages += [(self.pro_client, f"{reverse('professionals:appointments')}?status=rejected")]
        pages += [(self.admin_client, reverse('administration:user-detail', args=[u.pk])) for u in User.objects.all()]
        pages += [(self.admin_client, reverse('administration:users'))]
        hashes = list(User.objects.values_list('password', flat=True))
        for client, url in pages:
            body = client.get(url).content.decode()
            with self.subTest(url=url):
                for secret in hashes + ['pbkdf2_sha256', 'argon2', PASSWORD]:
                    self.assertNotIn(secret, body)
        closed = self.pro_client.get(reverse('professionals:appointments'), {'status': 'rejected'})
        self.assertNotContains(closed, '+256712345678')  # patient phone only while the visit is open
        self.assertNotContains(closed, 'Gate is green.')

    def test_missing_records_and_empty_results(self):
        missing = 999999
        for client, name in ((self.client, 'patients:professional-detail'),
                             (self.client, 'patients:request-appointment'),
                             (self.pro_client, 'professionals:edit-slot'),
                             (self.admin_client, 'administration:user-detail'),
                             (self.admin_client, 'administration:verification-detail'),
                             (self.admin_client, 'administration:hospital-detail'),
                             (self.admin_client, 'administration:appointment-detail')):
            with self.subTest(url=name):
                self.assertEqual(client.get(reverse(name, args=[missing])).status_code, 404)
        for client, name in ((self.client, 'patients:cancel-appointment'),
                             (self.client, 'patients:notification-read'),
                             (self.pro_client, 'professionals:accept-appointment'),
                             (self.pro_client, 'professionals:toggle-slot'),
                             (self.admin_client, 'administration:appointment-cancel'),
                             (self.admin_client, 'administration:hospital-review')):
            with self.subTest(post=name):
                self.assertEqual(client.post(reverse(name, args=[missing]), {'reason': 'x'}).status_code, 404)
        self.assertEqual(self.client.get('/patient/does-not-exist/').status_code, 404)
        empty = self.client.get(reverse('patients:professionals'), {'district': 'Nowhere'})
        self.assertContains(empty, 'No verified professionals match these filters.')
        self.assertContains(self.client.get(reverse('patients:appointments'), {'status': 'completed'}), 'empty-state')
        self.client.post(reverse('patients:notifications-read-all'))
        self.assertContains(self.client.get(reverse('patients:notifications'), {'show': 'unread'}),
                            'You have no unread notifications.')
