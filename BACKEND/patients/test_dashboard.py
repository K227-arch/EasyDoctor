"""
Tests for the patient dashboard pages. All data is created in the temporary
test database; appointments are made through appointments.services, as the
pages do.
"""

from datetime import date, time, timedelta

from django.contrib.auth import SESSION_KEY
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from appointments.models import Appointment, AppointmentStatus, CancelledBy
from appointments.services import accept_appointment, reject_appointment, request_appointment
from availability.models import AvailabilitySlot, kampala_now
from hospitals.models import Hospital, HospitalAffiliation
from hospitals.testing import approve_affiliation
from notifications.models import Notification, NotificationType
from professionals.models import ProfessionalProfile
from services.models import HomeCareService, ProfessionalService, ServiceCategory
from verification.models import OFFICIAL_PORTAL_URL, VerificationStatus

from .models import PatientProfile

Title = ProfessionalProfile.ProfessionalTitle
Practice = ProfessionalProfile.PracticeType
PASSWORD = 'Sunrise-Clinic-2026!'

_counter = iter(range(1000, 100000))

PATIENT_URLS = [
    ('patients:dashboard', {}),
    ('patients:find-healthcare', {}),
    ('patients:professionals', {}),
    ('patients:appointments', {}),
    ('patients:notifications', {}),
    ('patients:profile', {}),
    ('patients:change-password', {}),
]


def service(name):
    return HomeCareService.objects.get(name=name)


def tomorrow():
    return kampala_now().date() + timedelta(days=1)


class PatientDashboardTestCase(TestCase):
    def setUp(self):
        reviewer = User.objects.create_user(
            'reviewer@example.com', None, first_name='R', last_name='Viewer',
            role=User.Role.ADMINISTRATOR, is_staff=True,
        )
        reviewer.user_permissions.add(Permission.objects.get(codename='review_professionalverification'))
        self.reviewer = User.objects.get(pk=reviewer.pk)

        self.patient = self.make_patient('amina@example.com', 'Amina')
        self.client.force_login(self.patient)

    # -- helpers -------------------------------------------------------------

    def make_patient(self, email, first_name='Test', with_profile=True):
        user = User.objects.create_user(
            email, PASSWORD, first_name=first_name, last_name='Nakato',
            role=User.Role.PATIENT, phone_number='+256712345678',
        )
        if with_profile:
            PatientProfile.objects.create(user=user, district='Kampala', address='Plot 4, Kira Road')
        return user

    def make_professional(self, last_name, *, title=Title.NURSE, district='Kampala',
                          practice=Practice.INDEPENDENT, services=('Dressing changes',),
                          verify=True, expired=False, slots=1, bio='', affiliated=True, **verify_extra):
        """affiliated: give them an approved hospital affiliation (needed to be bookable)."""
        n = next(_counter)
        user = User.objects.create_user(
            f'{last_name.lower()}{n}@example.com', None, first_name='Grace', last_name=last_name,
            role=User.Role.HEALTHCARE_PROFESSIONAL, phone_number='+256700000001',
        )
        profile = ProfessionalProfile.objects.create(
            user=user, professional_title=title, registration_number=f'REG/{n}',
            professional_council=ProfessionalProfile.ProfessionalCouncil.UNMC,
            qualification='Diploma in Nursing', years_of_experience=6, district=district,
            practice_type=practice, address='Private practice address', bio=bio,
        )
        for name in services:
            ProfessionalService.objects.create(professional=profile, service=service(name))
        if affiliated:
            approve_affiliation(profile)
        if verify:
            record = profile.verification_records.get(status=VerificationStatus.PENDING)
            record.record_decision(
                status=VerificationStatus.VERIFIED, checked_by=self.reviewer,
                source_reference=f'{OFFICIAL_PORTAL_URL} - searched', notes='Checked.', **verify_extra,
            )
            if expired:
                # Verified once, then marked Expired (as the expiry job does).
                profile.verification_records.get(status=VerificationStatus.VERIFIED).mark_expired()
        for i in range(slots):
            AvailabilitySlot.objects.create(
                professional=profile, date=tomorrow() + timedelta(days=i),
                start_time=time(9), end_time=time(11),
            )
        return profile

    def first_slot(self, professional):
        return professional.availability_slots.order_by('date', 'start_time').first()

    def book(self, professional, patient=None, slot=None, name='Dressing changes'):
        return request_appointment(
            patient or self.patient, professional=professional,
            slot=slot or self.first_slot(professional), service=service(name),
        )

    def notify(self, recipient, title, is_read=False):
        n = next(_counter)
        return Notification.objects.create(
            recipient=recipient, title=title, message=f'Message {n}',
            notification_type=NotificationType.APPOINTMENT_ACCEPTED,
            event_key=f'test:{n}', is_read=is_read,
            read_at=kampala_now() if is_read else None,
        )


# -- Access -------------------------------------------------------------------


class AccessTests(PatientDashboardTestCase):
    def test_anonymous_visitors_are_sent_to_login(self):
        self.client.logout()
        for name, kwargs in PATIENT_URLS:
            url = reverse(name, kwargs=kwargs)
            self.assertRedirects(self.client.get(url), f"{reverse('accounts:login')}?next={url}")

    def test_other_roles_are_refused(self):
        professional = self.make_professional('Akello').user
        staff = User.objects.create_superuser(email='admin@example.com', password=PASSWORD, first_name='A', last_name='B')
        for user in (professional, staff):
            self.client.force_login(user)
            for name, kwargs in PATIENT_URLS:
                self.assertEqual(self.client.get(reverse(name, kwargs=kwargs)).status_code, 403, name)

    def test_every_page_loads_for_a_patient(self):
        for name, kwargs in PATIENT_URLS:
            response = self.client.get(reverse(name, kwargs=kwargs))
            self.assertEqual(response.status_code, 200, name)
            self.assertContains(response, 'app-sidebar')
            self.assertIn('no-store', response.headers['Cache-Control'])

    def test_actions_need_post(self):
        appointment = self.book(self.make_professional('Akello'))
        note = self.notify(self.patient, 'Hello')
        for url in (
            reverse('patients:cancel-appointment', args=[appointment.pk]),
            reverse('patients:notification-read', args=[note.pk]),
            reverse('patients:notifications-read-all'),
        ):
            self.assertEqual(self.client.get(url).status_code, 405)


# -- Overview -------------------------------------------------------------------


class DashboardOverviewTests(PatientDashboardTestCase):
    def test_statistics_come_from_the_database(self):
        pro = self.make_professional('Akello', slots=3)
        slots = list(pro.availability_slots.order_by('date'))
        pending = self.book(pro, slot=slots[0])
        accepted = self.book(pro, slot=slots[1])
        accept_appointment(pro.user, accepted)
        cancelled = self.book(pro, slot=slots[2])
        self.client.post(reverse('patients:cancel-appointment', args=[cancelled.pk]))

        # Another patient's appointment and notifications are not counted.
        other = self.make_patient('other@example.com')
        self.book(self.make_professional('Opio'), patient=other)
        self.notify(other, 'Not mine')
        self.notify(self.patient, 'Read one', is_read=True)
        unread_mine = Notification.objects.filter(recipient=self.patient, is_read=False).count()

        response = self.client.get(reverse('patients:dashboard'))
        self.assertEqual(response.context['stats'], {'upcoming': 1, 'pending': 1, 'completed': 0})
        self.assertEqual(response.context['unread_notifications'], unread_mine)
        self.assertEqual(
            [a.pk for a in response.context['next_visits']], [pending.pk, accepted.pk],
        )
        self.assertContains(response, 'Welcome, Amina')

    def test_new_patient_sees_zeros_and_no_visits(self):
        response = self.client.get(reverse('patients:dashboard'))
        self.assertEqual(response.context['stats'], {'upcoming': 0, 'pending': 0, 'completed': 0})
        self.assertEqual(response.context['unread_notifications'], 0)
        self.assertContains(response, 'You have no upcoming visits.')

    def test_patient_without_profile_is_asked_to_complete_it(self):
        self.client.force_login(self.make_patient('new@example.com', with_profile=False))
        response = self.client.get(reverse('patients:dashboard'))
        self.assertContains(response, 'complete your profile')
        self.assertRedirects(self.client.get(reverse('patients:appointments')), reverse('patients:profile'))


# -- Find healthcare -------------------------------------------------------------


class FindHealthcareTests(PatientDashboardTestCase):
    def test_shows_the_nine_catalogue_categories_with_service_links(self):
        response = self.client.get(reverse('patients:find-healthcare'))
        names = [c.name for c in response.context['categories']]
        self.assertEqual(names, list(ServiceCategory.objects.active().values_list('name', flat=True)))
        self.assertEqual(len(names), 9)
        for name in ('Elderly Care and Routine Checkups', 'Wound Care and Dressing', 'Postpartum Care'):
            self.assertContains(response, name)
        dressing = service('Dressing changes')
        self.assertContains(response, f"{reverse('patients:professionals')}?service={dressing.pk}")
        self.assertContains(response, 'bi-bandaid')

    def test_inactive_category_is_hidden(self):
        ServiceCategory.objects.filter(name='Injections').update(is_active=False)
        response = self.client.get(reverse('patients:find-healthcare'))
        self.assertNotIn('Injections', [c.name for c in response.context['categories']])


# -- Find professionals ----------------------------------------------------------------


class ProfessionalSearchTests(PatientDashboardTestCase):
    url = reverse('patients:professionals')

    def setUp(self):
        super().setUp()
        self.akello = self.make_professional('Akello', services=('Dressing changes', 'Wound cleaning'))
        self.mugisha = self.make_professional(
            'Mugisha', title=Title.DOCTOR, district='Wakiso', practice=Practice.HOSPITAL_AFFILIATED,
            services=('Diabetes monitoring',), slots=0)
        self.unverified = self.make_professional('Hidden', verify=False)
        self.expired = self.make_professional('Lapsed', expired=True)

    def names(self, **params):
        response = self.client.get(self.url, params)
        self.assertEqual(response.status_code, 200)
        return [p.user.last_name for p in response.context['page']]

    def test_only_eligible_verified_professionals_are_listed(self):
        self.assertEqual(self.names(), ['Akello', 'Mugisha'])

    def test_filters(self):
        self.assertEqual(self.names(service=service('Wound cleaning').pk), ['Akello'])
        self.assertEqual(self.names(district='wakiso'), ['Mugisha'])
        self.assertEqual(self.names(professional_title=Title.DOCTOR), ['Mugisha'])
        # practice_type is no longer a filter: the parameter is ignored.
        self.assertEqual(self.names(practice_type=Practice.INDEPENDENT), ['Akello', 'Mugisha'])
        self.assertEqual(self.names(available='on'), ['Akello'])
        self.assertEqual(self.names(available_date=tomorrow().isoformat()), ['Akello'])
        self.assertEqual(self.names(q='mugi'), ['Mugisha'])
        self.assertEqual(self.names(q='grace akello'), ['Akello'])
        self.assertEqual(self.names(q='nobody'), [])
        self.assertEqual(self.names(district='Kampala', professional_title=Title.DOCTOR), [])

    def test_invalid_filter_shows_an_error(self):
        response = self.client.get(self.url, {'available_date': '2000-01-01'})
        self.assertIsNone(response.context['page'])
        self.assertContains(response, 'Choose today or a future date.')
        # The error is in the collapsible panel, so the panel starts open.
        self.assertTrue(response.context['filters_open'])
        self.assertContains(response, 'class="collapse show" id="filterPanel"')

    def test_filter_panel_is_closed_by_default(self):
        response = self.client.get(self.url)
        self.assertFalse(response.context['filters_open'])
        self.assertEqual(response.context['active_filter_count'], 0)
        self.assertContains(response, 'class="collapse " id="filterPanel"')
        self.assertContains(response, 'aria-expanded="false"')
        self.assertNotContains(response, 'filter-toggle-badge')
        # Every filter is still in the page (inside the closed panel).
        for name in ('q', 'service', 'district', 'professional_title',
                     'available', 'available_date'):
            self.assertContains(response, f'name="{name}"')
        self.assertNotContains(response, 'name="practice_type"')

    def test_badge_counts_active_panel_filters_and_values_are_kept(self):
        response = self.client.get(self.url, {
            'q': 'akello', 'district': 'Kampala', 'available': 'on',
            'service': service('Wound cleaning').pk, 'page': '1',
        })
        # The name search and the page number are not panel filters.
        self.assertEqual(response.context['active_filter_count'], 3)
        self.assertContains(response, '3<span class="visually-hidden"> active</span>')
        self.assertFalse(response.context['filters_open'])
        self.assertContains(response, 'value="akello"')
        self.assertContains(response, 'value="Kampala"')
        self.assertEqual([p.user.last_name for p in response.context['page']], ['Akello'])

    def test_clear_links_go_back_to_the_unfiltered_page(self):
        response = self.client.get(self.url, {'district': 'Wakiso'})
        self.assertContains(response, f'<a class="results-clear" href="{self.url}">Clear all</a>', html=True)
        self.assertContains(response, f'href="{self.url}">Clear filters</a>')
        self.assertEqual(self.names(), ['Akello', 'Mugisha'])

    def test_card_shows_discovery_details_but_no_contact_details(self):
        hospital = Hospital.objects.create(
            name='Mengo Hospital', facility_type=Hospital.FacilityType.NATIONAL_REFERRAL,
            email='info@example-hospital.ug', phone_number='+256414123456',
            district='Kampala', address='Mengo Hill Road',
        )
        hospital.approve()
        affiliation = HospitalAffiliation.objects.create(
            hospital=hospital, professional=self.mugisha, position='Medical Officer',
            start_date=date(2024, 1, 15),
        )
        affiliation.approve()

        response = self.client.get(self.url)
        for text in ('Grace Mugisha', 'Medical Doctor', 'Diploma in Nursing', '6 years experience',
                     'Wakiso', 'Mengo Hospital', 'Verified',
                     reverse('patients:professional-detail', args=[self.mugisha.pk])):
            self.assertContains(response, text)
        for secret in (self.mugisha.user.email, '+256700000001', self.mugisha.registration_number,
                       'Private practice address'):
            self.assertNotContains(response, secret)
        # The legacy practice_type label is not shown; approved affiliations are.
        for legacy in ('Hospital-affiliated', 'Independent'):
            self.assertNotContains(response, legacy)

    def test_cards_do_not_preview_services_but_the_profile_lists_them_all(self):
        # Service names also appear in the filter dropdown, so check the card markup itself.
        response = self.client.get(self.url)
        self.assertNotContains(response, 'Services offered')
        self.assertNotContains(response, 'class="tag')
        self.assertNotContains(response, ' more</li>')

        response = self.client.get(reverse('patients:professional-detail', args=[self.akello.pk]))
        self.assertContains(response, 'Services offered')
        for name in ('Dressing changes', 'Wound cleaning'):
            self.assertContains(response, f'<li class="tag">{name}</li>', html=True)


class ProfessionalDetailTests(PatientDashboardTestCase):
    def test_profile_shows_details_services_and_slots(self):
        pro = self.make_professional('Akello', bio='Twenty years of community nursing.', slots=2)
        response = self.client.get(reverse('patients:professional-detail', args=[pro.pk]))
        self.assertContains(response, 'Grace Akello')
        self.assertContains(response, 'Twenty years of community nursing.')
        self.assertContains(response, 'Diploma in Nursing')
        self.assertContains(response, 'Wound Care and Dressing')  # service category heading
        self.assertContains(response, 'Dressing changes')
        self.assertEqual(len(response.context['slots']), 2)
        request_url = reverse('patients:request-appointment', args=[pro.pk])
        self.assertContains(response, f'{request_url}?slot={self.first_slot(pro).pk}')
        self.assertNotContains(response, pro.user.email)
        self.assertNotContains(response, pro.registration_number)

    def test_unverified_or_expired_professional_is_not_found(self):
        for pro in (self.make_professional('Hidden', verify=False),
                    self.make_professional('Lapsed', expired=True)):
            self.assertEqual(
                self.client.get(reverse('patients:professional-detail', args=[pro.pk])).status_code, 404,
            )
            self.assertEqual(
                self.client.get(reverse('patients:request-appointment', args=[pro.pk])).status_code, 404,
            )


# -- Requesting appointments --------------------------------------------------------------


class RequestAppointmentTests(PatientDashboardTestCase):
    def setUp(self):
        super().setUp()
        self.pro = self.make_professional('Akello')
        self.slot = self.first_slot(self.pro)
        self.url = reverse('patients:request-appointment', args=[self.pro.pk])

    def data(self, **overrides):
        return {
            'service': service('Dressing changes').pk,
            'slot': self.slot.pk,
            'address': 'Plot 4, Kira Road',
            'district': 'Kampala',
            'contact_number': '0712 345 678',
            'notes': 'Gate is blue.',
            **overrides,
        }

    def test_form_is_prefilled_from_the_profile(self):
        response = self.client.get(f'{self.url}?slot={self.slot.pk}')
        form = response.context['form']
        self.assertEqual(form.initial['address'], 'Plot 4, Kira Road')
        self.assertEqual(form.initial['district'], 'Kampala')
        self.assertEqual(form.initial['contact_number'], '+256712345678')
        self.assertEqual(form.initial['slot'], self.slot.pk)

    def test_successful_request_creates_a_pending_appointment(self):
        response = self.client.post(self.url, self.data(), follow=True)
        appointment = Appointment.objects.get()
        self.assertEqual(appointment.status, AppointmentStatus.PENDING)
        self.assertEqual(appointment.patient.user, self.patient)
        self.assertEqual(appointment.professional, self.pro)
        self.assertEqual(appointment.slot, self.slot)
        self.assertEqual(appointment.contact_number, '+256712345678')
        self.assertEqual(appointment.notes, 'Gate is blue.')
        self.assertRedirects(response, f"{reverse('patients:appointments')}?status=pending")
        self.assertContains(response, 'Your request has been sent')
        # The existing service notifies the professional.
        self.assertTrue(Notification.objects.filter(recipient=self.pro.user, appointment=appointment).exists())

    def test_slot_of_another_professional_is_refused(self):
        other_slot = self.first_slot(self.make_professional('Opio'))
        response = self.client.post(self.url, self.data(slot=other_slot.pk))
        self.assertIn('slot', response.context['form'].errors)
        self.assertFalse(Appointment.objects.exists())

    def test_booked_slot_is_refused(self):
        other = self.make_patient('other@example.com')
        self.book(self.pro, patient=other, slot=self.slot)
        response = self.client.post(self.url, self.data())
        self.assertIn('slot', response.context['form'].errors)
        self.assertEqual(Appointment.objects.count(), 1)

    def test_service_not_offered_is_refused(self):
        response = self.client.post(self.url, self.data(service=service('Diabetes monitoring').pk))
        self.assertIn('service', response.context['form'].errors)
        self.assertFalse(Appointment.objects.exists())

    def test_missing_address_is_refused(self):
        response = self.client.post(self.url, self.data(address=''))
        self.assertIn('address', response.context['form'].errors)
        self.assertFalse(Appointment.objects.exists())


# -- My appointments --------------------------------------------------------------------


class AppointmentListTests(PatientDashboardTestCase):
    url = reverse('patients:appointments')

    def setUp(self):
        super().setUp()
        self.pro = self.make_professional('Akello', slots=3)
        slots = list(self.pro.availability_slots.order_by('date'))
        self.pending = self.book(self.pro, slot=slots[0])
        self.accepted = self.book(self.pro, slot=slots[1])
        accept_appointment(self.pro.user, self.accepted)
        self.rejected = self.book(self.pro, slot=slots[2])
        reject_appointment(self.pro.user, self.rejected)
        self.other = self.make_patient('other@example.com')
        self.others = self.book(self.make_professional('Opio'), patient=self.other)

    def test_lists_only_own_appointments_with_details(self):
        response = self.client.get(self.url)
        listed = [a.pk for a in response.context['appointments']]
        self.assertCountEqual(listed, [self.pending.pk, self.accepted.pk, self.rejected.pk])
        self.assertContains(response, 'Grace Akello')
        self.assertContains(response, 'Dressing changes')
        self.assertContains(response, 'Plot 4, Kira Road, Kampala')
        self.assertContains(response, '09:00')

    def test_filter_by_status_and_counts(self):
        response = self.client.get(self.url, {'status': 'accepted'})
        self.assertEqual([a.pk for a in response.context['appointments']], [self.accepted.pk])
        counts = {tab['value']: tab['count'] for tab in response.context['tabs']}
        self.assertEqual(counts, {'': 3, 'pending': 1, 'accepted': 1, 'rejected': 1,
                                  'cancelled': 0, 'completed': 0})

    def test_unknown_status_shows_all(self):
        response = self.client.get(self.url, {'status': 'nonsense'})
        self.assertEqual(len(response.context['appointments']), 3)

    def test_cancel_buttons_only_for_open_appointments(self):
        response = self.client.get(self.url)
        for appointment in (self.pending, self.accepted):
            self.assertContains(response, reverse('patients:cancel-appointment', args=[appointment.pk]))
        self.assertNotContains(response, reverse('patients:cancel-appointment', args=[self.rejected.pk]))

    def test_patient_cancels_own_appointment_through_the_service(self):
        url = reverse('patients:cancel-appointment', args=[self.accepted.pk])
        response = self.client.post(url, {'reason': 'Feeling better.', 'next': f'{self.url}?status=accepted'})
        self.assertRedirects(response, f'{self.url}?status=accepted')
        self.accepted.refresh_from_db()
        self.assertEqual(self.accepted.status, AppointmentStatus.CANCELLED)
        self.assertEqual(self.accepted.cancelled_by, CancelledBy.PATIENT)
        self.assertEqual(self.accepted.cancellation_reason, 'Feeling better.')
        self.assertTrue(Notification.objects.filter(
            recipient=self.pro.user, notification_type=NotificationType.CANCELLED_BY_PATIENT,
        ).exists())

    def test_closed_appointment_cannot_be_cancelled(self):
        response = self.client.post(reverse('patients:cancel-appointment', args=[self.rejected.pk]), follow=True)
        self.assertContains(response, 'cannot be cancelled')
        self.rejected.refresh_from_db()
        self.assertEqual(self.rejected.status, AppointmentStatus.REJECTED)

    def test_another_patients_appointment_cannot_be_cancelled(self):
        response = self.client.post(reverse('patients:cancel-appointment', args=[self.others.pk]))
        self.assertEqual(response.status_code, 404)
        self.others.refresh_from_db()
        self.assertEqual(self.others.status, AppointmentStatus.PENDING)

    def test_unsafe_next_is_ignored(self):
        response = self.client.post(
            reverse('patients:cancel-appointment', args=[self.pending.pk]), {'next': 'https://evil.example.com/'},
        )
        self.assertRedirects(response, self.url)


# -- Notifications -----------------------------------------------------------------------


class NotificationTests(PatientDashboardTestCase):
    url = reverse('patients:notifications')

    def setUp(self):
        super().setUp()
        self.unread = self.notify(self.patient, 'Appointment accepted')
        self.read = self.notify(self.patient, 'Old news', is_read=True)
        self.others = self.notify(self.make_patient('other@example.com'), 'Somebody else')

    def test_lists_own_notifications_with_read_state(self):
        response = self.client.get(self.url)
        listed = [n.pk for n in response.context['page']]
        self.assertCountEqual(listed, [self.unread.pk, self.read.pk])
        self.assertContains(response, 'is-unread', count=1)
        self.assertContains(response, 'Unread: </span>Appointment accepted', html=False)
        self.assertNotContains(response, 'Somebody else')

    def test_unread_filter(self):
        response = self.client.get(self.url, {'show': 'unread'})
        self.assertEqual([n.pk for n in response.context['page']], [self.unread.pk])

    def test_mark_one_as_read(self):
        response = self.client.post(reverse('patients:notification-read', args=[self.unread.pk]))
        self.assertRedirects(response, self.url)
        self.unread.refresh_from_db()
        self.assertTrue(self.unread.is_read)
        self.assertIsNotNone(self.unread.read_at)

    def test_cannot_mark_another_users_notification(self):
        response = self.client.post(reverse('patients:notification-read', args=[self.others.pk]))
        self.assertEqual(response.status_code, 404)
        self.others.refresh_from_db()
        self.assertFalse(self.others.is_read)

    def test_mark_all_as_read_only_touches_own(self):
        self.notify(self.patient, 'Another')
        response = self.client.post(reverse('patients:notifications-read-all'), follow=True)
        self.assertContains(response, '2 notifications marked as read.')
        self.assertFalse(Notification.objects.filter(recipient=self.patient, is_read=False).exists())
        self.others.refresh_from_db()
        self.assertFalse(self.others.is_read)

    def test_unread_count_in_the_top_bar(self):
        response = self.client.get(reverse('patients:dashboard'))
        self.assertContains(response, 'Notifications, 1 unread')


# -- Profile ------------------------------------------------------------------------------


class ProfileTests(PatientDashboardTestCase):
    url = reverse('patients:profile')

    def data(self, **overrides):
        return {
            'first_name': 'Amina', 'last_name': 'Namubiru', 'phone_number': '0772 111 222',
            'district': 'Wakiso', 'address': 'Plot 9, Entebbe Road',
            'date_of_birth': '1990-05-17', 'gender': 'female', **overrides,
        }

    def test_profile_shows_current_details(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'amina@example.com')
        self.assertContains(response, 'Kampala')
        self.assertContains(response, 'readonly')

    def test_update_details(self):
        response = self.client.post(self.url, self.data(), follow=True)
        self.assertContains(response, 'Your profile has been updated.')
        self.patient.refresh_from_db()
        profile = self.patient.patient_profile
        self.assertEqual(self.patient.last_name, 'Namubiru')
        self.assertEqual(self.patient.phone_number, '+256772111222')
        self.assertEqual(profile.district, 'Wakiso')
        self.assertEqual(profile.address, 'Plot 9, Entebbe Road')
        self.assertEqual(profile.date_of_birth, date(1990, 5, 17))
        self.assertEqual(profile.gender, PatientProfile.Gender.FEMALE)

    def test_email_role_and_staff_flags_cannot_be_changed(self):
        self.client.post(self.url, self.data(
            email='new@example.com', role=User.Role.ADMINISTRATOR, is_staff='on', is_superuser='on',
        ))
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.email, 'amina@example.com')
        self.assertEqual(self.patient.role, User.Role.PATIENT)
        self.assertFalse(self.patient.is_staff)
        self.assertFalse(self.patient.is_superuser)

    def test_invalid_data_is_rejected(self):
        response = self.client.post(self.url, self.data(
            phone_number='12345', district='  ', date_of_birth=(kampala_now().date() + timedelta(days=1)).isoformat(),
        ))
        self.assertIn('phone_number', response.context['account_form'].errors)
        self.assertIn('district', response.context['profile_form'].errors)
        self.assertIn('date_of_birth', response.context['profile_form'].errors)
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.last_name, 'Nakato')  # nothing saved

    def test_patient_without_profile_can_create_it(self):
        user = self.make_patient('new@example.com', with_profile=False)
        self.client.force_login(user)
        self.client.post(self.url, self.data())
        self.assertEqual(PatientProfile.objects.get(user=user).district, 'Wakiso')


class ChangePasswordTests(PatientDashboardTestCase):
    url = reverse('patients:change-password')
    new_password = 'Mountain-View-2027!'

    def test_wrong_current_password_is_refused(self):
        response = self.client.post(self.url, {
            'old_password': 'wrong', 'new_password1': self.new_password, 'new_password2': self.new_password,
        })
        self.assertIn('old_password', response.context['form'].errors)
        self.patient.refresh_from_db()
        self.assertTrue(self.patient.check_password(PASSWORD))

    def test_mismatched_new_passwords_are_refused(self):
        response = self.client.post(self.url, {
            'old_password': PASSWORD, 'new_password1': self.new_password, 'new_password2': 'Other-2027!',
        })
        self.assertIn('new_password2', response.context['form'].errors)

    def test_password_is_changed_and_patient_stays_signed_in(self):
        response = self.client.post(self.url, {
            'old_password': PASSWORD, 'new_password1': self.new_password, 'new_password2': self.new_password,
        }, follow=True)
        self.assertRedirects(response, reverse('patients:profile'))
        self.assertContains(response, 'Your password has been changed.')
        self.patient.refresh_from_db()
        self.assertTrue(self.patient.check_password(self.new_password))
        self.assertEqual(int(self.client.session[SESSION_KEY]), self.patient.pk)
