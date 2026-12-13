"""
Frontend <-> backend integration tests.

Unlike the per-app tests, these drive the site only through HTTP, the way a
browser does: they follow the links the pages actually render, submit the
real forms, and check what each role sees afterwards. Nothing is changed by
calling models or services directly, except to set up the starting data
(an administrator account and the seeded service catalogue).

  NavigationTests          landing page, login/registration links, the
                           after-login redirect, logout, every sidebar link
                           of every role, and role isolation.
  PatientJourneyTests      register -> log in -> browse services -> search and
                           filter -> profile -> request -> status -> cancel ->
                           notifications -> update profile.
  ProfessionalJourneyTests register -> pending verification -> verified by an
                           administrator -> profile -> services -> availability
                           -> respond to a patient's request.
"""

from datetime import timedelta
from html.parser import HTMLParser
from urllib.parse import urlsplit

from django.test import Client, TestCase
from django.urls import Resolver404, resolve, reverse

from accounts.models import User
from appointments.models import Appointment, AppointmentStatus
from availability.models import AvailabilitySlot, kampala_now
from hospitals.models import ApprovalStatus
from hospitals.testing import approved_hospital
from notifications.models import Notification, NotificationType
from professionals.models import ProfessionalProfile
from services.models import HomeCareService, ServiceCategory
from verification.models import OFFICIAL_PORTAL_URL, VerificationStatus

PASSWORD = 'Sunrise-Clinic-2026!'

PATIENT_FORM = {
    'first_name': 'Amina', 'last_name': 'Nakato', 'email': 'amina@example.com',
    'phone_number': '0712 345 678', 'district': 'Kampala',
    'password1': PASSWORD, 'password2': PASSWORD,
}
PROFESSIONAL_FORM = {
    'first_name': 'Grace', 'last_name': 'Akello', 'email': 'grace@example.com',
    'phone_number': '+256772000111',
    'professional_title': ProfessionalProfile.ProfessionalTitle.NURSE,
    'professional_council': ProfessionalProfile.ProfessionalCouncil.UNMC,
    'registration_number': 'UNMC/12345', 'qualification': 'Diploma in Nursing',
    'years_of_experience': '6', 'district': 'Kampala',
    'password1': PASSWORD, 'password2': PASSWORD,
}


# -- Page helpers ---------------------------------------------------------------------


class _LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.form_actions = [], []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'a' and attrs.get('href'):
            self.links.append(attrs['href'])
        elif tag == 'form' and attrs.get('action'):
            self.form_actions.append(attrs['action'])


def page_links(response):
    """Internal links on a page: paths without the #fragment, no static/media files."""
    parser = _LinkParser()
    parser.feed(response.content.decode())
    links = set()
    for href in parser.links:
        parts = urlsplit(href)
        if parts.scheme or parts.netloc or href.startswith(('#', 'tel:', 'mailto:')):
            continue  # external, same-page or phone links
        if parts.path.startswith(('/static/', '/media/')):
            continue
        links.add(parts.path + (f'?{parts.query}' if parts.query else ''))
    return links, parser.form_actions


def login_via_form(client, email, password=PASSWORD):
    """Log in with the login page form and follow the redirect to the dashboard."""
    return client.post(reverse('accounts:login'), {'username': email, 'password': password}, follow=True)


class IntegrationTestCase(TestCase):
    def setUp(self):
        self.admin_client = Client()
        self.admin = User.objects.create_superuser(
            email='admin@example.com', password=PASSWORD, first_name='Ada', last_name='Admin',
        )
        self.admin_client.force_login(self.admin)

    def register_patient(self, client=None, **changes):
        client = client or self.client
        return client.post(reverse('accounts:register-patient'), {**PATIENT_FORM, **changes}, follow=True)

    def register_professional(self, client, **changes):
        return client.post(reverse('accounts:register-professional'), {**PROFESSIONAL_FORM, **changes}, follow=True)

    def admin_verifies(self, profile):
        """An administrator records a Verified result on the administrator dashboard."""
        record = profile.verification_records.get(status=VerificationStatus.PENDING)
        response = self.admin_client.post(
            reverse('administration:verification-detail', args=[record.pk]),
            {'status': 'verified', 'source_reference': f'{OFFICIAL_PORTAL_URL} - found',
             'notes': 'Licence active.',
             'licence_expiry_date': (kampala_now().date() + timedelta(days=365)).isoformat()},
        )
        self.assertEqual(response.status_code, 302, 'the verification decision was not accepted')

    def admin_approves_affiliation_request(self, client, profile):
        """
        The professional requests an affiliation with an approved hospital on
        their affiliations page, and an administrator approves it on the
        administrator dashboard.
        """
        hospital = approved_hospital()
        client.post(reverse('professionals:affiliations'), {
            'hospital': hospital.pk, 'position': 'Ward Nurse', 'start_date': '2024-01-15',
        })
        affiliation = profile.hospital_affiliations.get(hospital=hospital, status=ApprovalStatus.PENDING)
        self.admin_client.post(reverse('administration:affiliation-review', args=[affiliation.pk]),
                               {'action': 'approve'})
        affiliation.refresh_from_db()
        self.assertEqual(affiliation.status, ApprovalStatus.APPROVED, 'the affiliation was not approved')
        return affiliation

    def ready_professional(self, client):
        """
        A professional registered, verified, with an approved hospital
        affiliation, offering a service, with two open slots.
        """
        self.register_professional(client)
        profile = ProfessionalProfile.objects.get(user__email=PROFESSIONAL_FORM['email'])
        self.admin_verifies(profile)
        self.admin_approves_affiliation_request(client, profile)
        service = HomeCareService.objects.get(name='Dressing changes')
        client.post(reverse('professionals:services'), {'services': [service.pk]})
        day = kampala_now().date() + timedelta(days=2)
        for start, end in (('09:00', '10:00'), ('11:00', '12:00')):
            client.post(reverse('professionals:availability'),
                        {'date': day.isoformat(), 'start_time': start, 'end_time': end})
        self.assertEqual(profile.availability_slots.count(), 2)
        return profile, service


# -- Navigation --------------------------------------------------------------------------


class NavigationTests(IntegrationTestCase):
    def assert_links_work(self, client, start_url, prefix=None, depth=2):
        """
        Follow every internal link from `start_url` (and from the pages it leads
        to, within `prefix`) and check none is broken, and every form posts to a
        real route. Returns the set of pages visited.
        """
        seen, frontier = set(), {start_url}
        for _ in range(depth):
            next_frontier = set()
            for url in sorted(frontier - seen):
                seen.add(url)
                response = client.get(url)
                self.assertLess(response.status_code, 400, f'{url} returned {response.status_code}')
                if response.status_code != 200 or 'text/html' not in response.get('Content-Type', ''):
                    continue
                links, actions = page_links(response)
                for action in actions:
                    try:
                        resolve(urlsplit(action).path)
                    except Resolver404:
                        self.fail(f'a form on {url} posts to {action}, which is not a route')
                next_frontier |= {
                    link for link in links
                    if prefix is None or link.startswith(prefix)
                }
            frontier = next_frontier
        for url in sorted(frontier - seen):  # last level: just check they load
            self.assertLess(client.get(url).status_code, 400, f'{url} is broken')
            seen.add(url)
        return seen

    def test_landing_page_links_work_for_visitors(self):
        visited = self.assert_links_work(self.client, reverse('home'), depth=2)
        for name in ('accounts:login', 'accounts:register', 'accounts:register-patient',
                     'accounts:register-professional', 'accounts:password-reset'):
            self.assertIn(reverse(name), visited, f'{name} is not reachable from the landing page')

    def test_landing_page_shows_the_catalogue_and_no_placeholders(self):
        response = self.client.get(reverse('home'))
        for category in ServiceCategory.objects.active():
            self.assertContains(response, category.name)
        self.assertNotContains(response, 'data-coming-soon')

    def test_each_role_lands_on_its_own_dashboard_after_login(self):
        self.register_patient(Client())
        self.register_professional(Client())
        expected = {
            PATIENT_FORM['email']: 'patients:dashboard',
            PROFESSIONAL_FORM['email']: 'professionals:dashboard',
            self.admin.email: 'administration:dashboard',
        }
        for email, dashboard in expected.items():
            with self.subTest(email=email):
                response = login_via_form(Client(), email)
                self.assertEqual(response.redirect_chain[-1][0], reverse(dashboard))
                self.assertEqual(response.status_code, 200)

    def test_landing_page_my_dashboard_button_goes_to_the_right_dashboard(self):
        self.register_patient()
        response = self.client.get(reverse('home'))
        self.assertContains(response, reverse('accounts:dashboard'))
        self.assertRedirects(self.client.get(reverse('accounts:dashboard')), reverse('patients:dashboard'))

    def test_logout(self):
        self.register_patient()
        self.assertEqual(self.client.get(reverse('accounts:logout')).status_code, 405)  # never a plain link
        response = self.client.post(reverse('accounts:logout'), follow=True)
        self.assertContains(response, 'You have been logged out.')
        self.assertRedirects(
            self.client.get(reverse('patients:dashboard')),
            f"{reverse('accounts:login')}?next={reverse('patients:dashboard')}",
        )

    def test_every_patient_page_link_works(self):
        self.ready_professional(Client())
        self.register_patient()
        visited = self.assert_links_work(self.client, reverse('patients:dashboard'), prefix='/patient/')
        for name in ('dashboard', 'find-healthcare', 'professionals', 'appointments',
                     'notifications', 'profile', 'change-password'):
            self.assertIn(reverse(f'patients:{name}'), visited, f'patients:{name} is not linked')

    def test_every_professional_page_link_works(self):
        pro_client = Client()
        self.ready_professional(pro_client)
        visited = self.assert_links_work(pro_client, reverse('professionals:dashboard'), prefix='/professional/')
        for name in ('dashboard', 'appointments', 'availability', 'services', 'notifications',
                     'profile', 'affiliations', 'change-password'):
            self.assertIn(reverse(f'professionals:{name}'), visited, f'professionals:{name} is not linked')

    def test_every_administrator_page_link_works(self):
        self.ready_professional(Client())
        visited = self.assert_links_work(self.admin_client, reverse('administration:dashboard'),
                                         prefix='/administration/')
        for name in ('dashboard', 'users', 'verifications', 'hospitals', 'affiliations', 'services',
                     'appointments', 'notifications', 'reports'):
            self.assertIn(reverse(f'administration:{name}'), visited, f'administration:{name} is not linked')

    def test_roles_cannot_open_each_others_dashboards(self):
        patient, pro = Client(), Client()
        self.register_patient(patient)
        self.register_professional(pro)
        dashboards = {
            'patient': (patient, '/patient/', reverse('patients:dashboard')),
            'professional': (pro, '/professional/', reverse('professionals:dashboard')),
            'administrator': (self.admin_client, '/administration/', reverse('administration:dashboard')),
        }
        pages = {
            '/patient/': [reverse(f'patients:{n}') for n in
                          ('dashboard', 'find-healthcare', 'professionals', 'appointments', 'notifications', 'profile')],
            '/professional/': [reverse(f'professionals:{n}') for n in
                               ('dashboard', 'appointments', 'availability', 'services', 'notifications', 'profile')],
            '/administration/': [reverse(f'administration:{n}') for n in
                                 ('dashboard', 'users', 'verifications', 'appointments', 'reports')],
        }
        for role, (client, own_prefix, _) in dashboards.items():
            for prefix, urls in pages.items():
                for url in urls:
                    with self.subTest(role=role, url=url):
                        expected = 200 if prefix == own_prefix else 403
                        self.assertEqual(client.get(url).status_code, expected)
        # Patients and professionals cannot open the Django admin either.
        for client in (patient, pro):
            self.assertNotEqual(client.get(reverse('admin:index')).status_code, 200)


# -- Patient journey ------------------------------------------------------------------------


class PatientJourneyTests(IntegrationTestCase):
    def setUp(self):
        super().setUp()
        self.pro_client = Client()
        self.profile, self.service = self.ready_professional(self.pro_client)
        self.slots = list(self.profile.availability_slots.order_by('start_time'))

    def test_registration_and_login(self):
        response = self.register_patient()
        self.assertRedirects(response, reverse('patients:dashboard'))
        self.assertContains(response, 'Welcome to EasyDoctor')
        user = User.objects.get(email=PATIENT_FORM['email'])
        self.assertEqual((user.role, user.is_staff, user.patient_profile.district),
                         (User.Role.PATIENT, False, 'Kampala'))
        self.client.post(reverse('accounts:logout'))
        response = login_via_form(self.client, 'AMINA@example.com')  # email is case-insensitive
        self.assertEqual(response.redirect_chain[-1][0], reverse('patients:dashboard'))

    def test_viewing_service_categories(self):
        self.register_patient()
        response = self.client.get(reverse('patients:find-healthcare'))
        self.assertEqual(len(response.context['categories']), 9)
        self.assertContains(response, 'Dressing changes')
        # Each service links to a search for professionals offering it.
        links, _ = page_links(response)
        search = f"{reverse('patients:professionals')}?service={self.service.pk}"
        self.assertIn(search, links)
        self.assertIn(self.profile, self.client.get(search).context['page'].object_list)

    def search(self, **params):
        response = self.client.get(reverse('patients:professionals'), params)
        self.assertEqual(response.status_code, 200)
        page = response.context['page']
        self.assertIsNotNone(page, 'the search form rejected these filters')
        return list(page.object_list)  # an empty Page is falsy, so test for None explicitly

    def test_search_and_filters(self):
        self.register_patient()
        slot_day = self.slots[0].date.isoformat()
        self.assertEqual(self.search(), [self.profile])
        self.assertEqual(self.search(q='akello'), [self.profile])
        self.assertEqual(self.search(q='nobody'), [])
        self.assertEqual(self.search(service=self.service.pk), [self.profile])
        other = HomeCareService.objects.get(name='Diabetes monitoring')
        self.assertEqual(self.search(service=other.pk), [])
        self.assertEqual(self.search(district='kampala'), [self.profile])
        self.assertEqual(self.search(district='Gulu'), [])
        self.assertEqual(self.search(professional_title='nurse'), [self.profile])
        self.assertEqual(self.search(professional_title='doctor'), [])
        self.assertEqual(self.search(practice_type='hospital_affiliated', available='on'), [self.profile])  # ignored
        self.assertEqual(self.search(available_date=slot_day), [self.profile])
        later = (self.slots[0].date + timedelta(days=5)).isoformat()
        self.assertEqual(self.search(available_date=later), [])

    def test_unverified_professionals_are_not_listed(self):
        self.register_professional(Client(), email='new@example.com', registration_number='UNMC/777')
        self.register_patient()
        self.assertEqual(self.search(), [self.profile])
        unverified = ProfessionalProfile.objects.get(user__email='new@example.com')
        response = self.client.get(reverse('patients:professional-detail', args=[unverified.pk]))
        self.assertEqual(response.status_code, 404)

    def test_profile_and_availability_then_request_status_cancel_and_notifications(self):
        self.register_patient()
        patient = User.objects.get(email=PATIENT_FORM['email'])

        # Professional profile with availability
        detail = self.client.get(reverse('patients:professional-detail', args=[self.profile.pk]))
        self.assertContains(detail, 'Grace Akello')
        self.assertContains(detail, 'Dressing changes')
        self.assertEqual(detail.context['slots'], self.slots)
        links, _ = page_links(detail)
        request_url = reverse('patients:request-appointment', args=[self.profile.pk])
        self.assertTrue(any(link.startswith(request_url) for link in links), 'no link to request a visit')

        # Submit an appointment request through the form
        form_page = self.client.get(request_url, {'slot': self.slots[0].pk})
        self.assertEqual(form_page.context['form'].initial['slot'], self.slots[0].pk)
        response = self.client.post(request_url, {
            'service': self.service.pk, 'slot': self.slots[0].pk, 'address': 'Plot 4, Kira Road',
            'district': 'Kampala', 'contact_number': '0712 345 678', 'notes': 'Gate is green.',
        }, follow=True)
        self.assertRedirects(response, f"{reverse('patients:appointments')}?status=pending")
        appointment = Appointment.objects.get(patient__user=patient)
        self.assertEqual(appointment.status, AppointmentStatus.PENDING)
        self.assertContains(response, 'Pending')

        # The slot is no longer offered to patients
        detail = self.client.get(reverse('patients:professional-detail', args=[self.profile.pk]))
        self.assertEqual(detail.context['slots'], [self.slots[1]])

        # Both sides are notified; the professional sees the request
        self.assertContains(self.client.get(reverse('patients:notifications')), 'Appointment request submitted')
        pro_list = self.pro_client.get(reverse('professionals:appointments'), {'status': 'pending'})
        self.assertContains(pro_list, 'Amina Nakato')

        # The professional accepts; the patient sees the new status and a notification
        self.pro_client.post(reverse('professionals:accept-appointment', args=[appointment.pk]))
        response = self.client.get(reverse('patients:appointments'), {'status': 'accepted'})
        self.assertEqual([a.pk for a in response.context['appointments']], [appointment.pk])
        self.assertContains(self.client.get(reverse('patients:notifications')), 'Appointment accepted')
        dashboard = self.client.get(reverse('patients:dashboard'))
        self.assertEqual(dashboard.context['stats']['upcoming'], 1)

        # Mark notifications read
        unread = Notification.objects.filter(recipient=patient, is_read=False)
        self.client.post(reverse('patients:notification-read', args=[unread.first().pk]))
        self.client.post(reverse('patients:notifications-read-all'))
        self.assertFalse(Notification.objects.filter(recipient=patient, is_read=False).exists())

        # The patient cancels; the professional is told, with the reason
        response = self.client.post(
            reverse('patients:cancel-appointment', args=[appointment.pk]),
            {'reason': 'Feeling better.', 'next': reverse('patients:appointments')}, follow=True,
        )
        self.assertContains(response, 'Your appointment has been cancelled.')
        appointment.refresh_from_db()
        self.assertEqual((appointment.status, appointment.cancelled_by, appointment.cancellation_reason),
                         (AppointmentStatus.CANCELLED, 'patient', 'Feeling better.'))
        self.assertTrue(Notification.objects.filter(
            recipient=self.profile.user, notification_type=NotificationType.CANCELLED_BY_PATIENT).exists())
        self.assertContains(self.pro_client.get(reverse('professionals:notifications')), 'Feeling better.')

        # The administrator sees the same appointment and its cancellation record
        admin_view = self.admin_client.get(reverse('administration:appointment-detail', args=[appointment.pk]))
        self.assertContains(admin_view, 'Feeling better.')

        # A cancelled appointment cannot be cancelled again
        response = self.client.post(reverse('patients:cancel-appointment', args=[appointment.pk]), follow=True)
        self.assertContains(response, 'cannot be')

    def test_patient_cannot_see_or_cancel_someone_elses_appointment(self):
        other = Client()
        self.register_patient(other, email='other@example.com')
        other.post(reverse('patients:request-appointment', args=[self.profile.pk]), {
            'service': self.service.pk, 'slot': self.slots[0].pk, 'address': 'Plot 9',
            'district': 'Kampala', 'contact_number': '0712 345 679',
        })
        appointment = Appointment.objects.get()
        self.register_patient()
        self.assertEqual(list(self.client.get(reverse('patients:appointments')).context['appointments']), [])
        response = self.client.post(reverse('patients:cancel-appointment', args=[appointment.pk]))
        self.assertEqual(response.status_code, 404)
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, AppointmentStatus.PENDING)

    def test_updating_the_patient_profile(self):
        self.register_patient()
        response = self.client.post(reverse('patients:profile'), {
            'first_name': 'Amina', 'last_name': 'Nakato-Ssali', 'phone_number': '0772 000 111',
            'district': 'Wakiso', 'address': 'Kira town', 'date_of_birth': '1990-05-04', 'gender': 'female',
        }, follow=True)
        self.assertContains(response, 'Your profile has been updated.')
        user = User.objects.get(email=PATIENT_FORM['email'])
        self.assertEqual((user.last_name, user.phone_number), ('Nakato-Ssali', '+256772000111'))
        self.assertEqual((user.patient_profile.district, user.patient_profile.gender), ('Wakiso', 'female'))
        self.assertEqual(user.role, User.Role.PATIENT)  # cannot be changed from the profile


# -- Professional journey --------------------------------------------------------------------


class ProfessionalJourneyTests(IntegrationTestCase):
    def setUp(self):
        super().setUp()
        self.register_professional(self.client)
        self.profile = ProfessionalProfile.objects.get(user__email=PROFESSIONAL_FORM['email'])

    def test_registration_and_login(self):
        user = self.profile.user
        self.assertEqual((user.role, user.is_staff), (User.Role.HEALTHCARE_PROFESSIONAL, False))
        self.client.post(reverse('accounts:logout'))
        response = login_via_form(self.client, PROFESSIONAL_FORM['email'])
        self.assertEqual(response.redirect_chain[-1][0], reverse('professionals:dashboard'))

    def test_verification_status_follows_the_administrators_decision(self):
        dashboard = self.client.get(reverse('professionals:dashboard'))
        self.assertEqual(dashboard.context['verification'].status, 'pending')
        self.assertContains(dashboard, 'Pending verification')
        # The pending check is waiting in the administrator's queue.
        queue = self.admin_client.get(reverse('administration:verifications'))
        self.assertContains(queue, 'UNMC/12345')

        self.admin_verifies(self.profile)
        dashboard = self.client.get(reverse('professionals:dashboard'))
        self.assertEqual(dashboard.context['verification'].status, 'verified')
        self.assertTrue(dashboard.context['readiness']['verified'])

    def test_rejection_is_shown_without_the_reviewers_notes(self):
        record = self.profile.verification_records.get()
        self.admin_client.post(reverse('administration:verification-detail', args=[record.pk]), {
            'status': 'rejected', 'source_reference': OFFICIAL_PORTAL_URL, 'notes': 'Internal: number not on portal.',
        })
        response = self.client.get(reverse('professionals:dashboard'))
        self.assertEqual(response.context['verification'].status, 'rejected')
        self.assertNotContains(response, 'Internal: number not on portal.')

    def test_updating_the_professional_profile(self):
        response = self.client.post(reverse('professionals:profile'), {
            'phone_number': '+256772000999', 'bio': 'Home nursing for 6 years.', 'qualification': 'BSc Nursing',
            'years_of_experience': '7', 'district': 'Wakiso', 'address': 'Kira',
            'registration_number': 'FAKE/1', 'professional_council': 'umdpc',  # not editable here
        }, follow=True)
        self.assertContains(response, 'Your profile has been updated.')
        self.profile.refresh_from_db()
        self.assertEqual((self.profile.qualification, self.profile.years_of_experience, self.profile.district),
                         ('BSc Nursing', 7, 'Wakiso'))
        self.assertEqual((self.profile.registration_number, self.profile.professional_council), ('UNMC/12345', 'unmc'))
        self.assertEqual(self.profile.user.phone_number, '+256772000999')

    def test_selecting_and_removing_services(self):
        chosen = list(HomeCareService.objects.filter(name__in=['Dressing changes', 'Wound cleaning']))
        response = self.client.post(reverse('professionals:services'),
                                    {'services': [s.pk for s in chosen]}, follow=True)
        self.assertContains(response, '2 services added')
        self.assertEqual(set(self.profile.service_assignments.values_list('service', flat=True)),
                         {s.pk for s in chosen})
        self.client.post(reverse('professionals:remove-service', args=[chosen[0].pk]))
        self.assertEqual(list(self.profile.service_assignments.values_list('service', flat=True)), [chosen[1].pk])
        # A deactivated service can no longer be chosen.
        inactive = HomeCareService.objects.get(name='Diabetes monitoring')
        self.admin_client.post(reverse('administration:service-set-active', args=[inactive.pk]), {'active': '0'})
        response = self.client.post(reverse('professionals:services'), {'services': [chosen[1].pk, inactive.pk]})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.profile.service_assignments.filter(service=inactive).exists())

    def test_managing_availability(self):
        day = kampala_now().date() + timedelta(days=3)
        url = reverse('professionals:availability')
        self.client.post(url, {'date': day.isoformat(), 'start_time': '09:00', 'end_time': '10:00'})
        slot = AvailabilitySlot.objects.get(professional=self.profile)
        # Overlaps and past dates are refused with a message on the form
        response = self.client.post(url, {'date': day.isoformat(), 'start_time': '09:30', 'end_time': '10:30'})
        self.assertIn('start_time', response.context['form'].errors)
        yesterday = (kampala_now().date() - timedelta(days=1)).isoformat()
        response = self.client.post(url, {'date': yesterday, 'start_time': '09:00', 'end_time': '10:00'})
        self.assertTrue(response.context['form'].errors)
        self.assertEqual(AvailabilitySlot.objects.filter(professional=self.profile).count(), 1)
        # Edit, mark unavailable and available again, then remove
        self.client.post(reverse('professionals:edit-slot', args=[slot.pk]),
                         {'date': day.isoformat(), 'start_time': '14:00', 'end_time': '15:30', 'is_available': 'on'})
        slot.refresh_from_db()
        self.assertEqual(slot.start_time.strftime('%H:%M'), '14:00')
        self.client.post(reverse('professionals:toggle-slot', args=[slot.pk]))
        slot.refresh_from_db()
        self.assertFalse(slot.is_available)
        self.client.post(reverse('professionals:toggle-slot', args=[slot.pk]))
        slot.refresh_from_db()
        self.assertTrue(slot.is_available)
        self.client.post(reverse('professionals:remove-slot', args=[slot.pk]))
        self.assertFalse(AvailabilitySlot.objects.filter(pk=slot.pk).exists())

    def test_only_verified_professionals_with_services_and_slots_are_bookable(self):
        patient = Client()
        self.register_patient(patient)
        search = reverse('patients:professionals')
        self.assertEqual(list(patient.get(search).context['page'].object_list), [])
        self.admin_verifies(self.profile)
        service = HomeCareService.objects.get(name='Dressing changes')
        self.client.post(reverse('professionals:services'), {'services': [service.pk]})
        day = kampala_now().date() + timedelta(days=2)
        self.client.post(reverse('professionals:availability'),
                         {'date': day.isoformat(), 'start_time': '09:00', 'end_time': '10:00'})
        # Verified, with a service and a slot, but no approved hospital affiliation yet.
        self.assertEqual(list(patient.get(search).context['page'].object_list), [])
        self.admin_approves_affiliation_request(self.client, self.profile)
        self.assertEqual(list(patient.get(search).context['page'].object_list), [self.profile])
        readiness = self.client.get(reverse('professionals:dashboard')).context['readiness']
        self.assertTrue(readiness['bookable'])

    def test_responding_to_requests(self):
        self.admin_verifies(self.profile)
        self.admin_approves_affiliation_request(self.client, self.profile)
        service = HomeCareService.objects.get(name='Dressing changes')
        self.client.post(reverse('professionals:services'), {'services': [service.pk]})
        day = kampala_now().date() + timedelta(days=2)
        for start, end in (('09:00', '10:00'), ('11:00', '12:00')):
            self.client.post(reverse('professionals:availability'),
                             {'date': day.isoformat(), 'start_time': start, 'end_time': end})
        slots = list(self.profile.availability_slots.order_by('start_time'))
        patient = Client()
        self.register_patient(patient)
        for slot in slots:
            patient.post(reverse('patients:request-appointment', args=[self.profile.pk]), {
                'service': service.pk, 'slot': slot.pk, 'address': 'Plot 4',
                'district': 'Kampala', 'contact_number': '0712 345 678',
            })
        first, second = Appointment.objects.order_by('start_time')
        dashboard = self.client.get(reverse('professionals:dashboard'))
        self.assertEqual(dashboard.context['stats']['pending'], 2)
        self.assertContains(self.client.get(reverse('professionals:notifications')), 'New appointment request')

        self.client.post(reverse('professionals:accept-appointment', args=[first.pk]))
        self.client.post(reverse('professionals:reject-appointment', args=[second.pk]))
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.status, second.status), (AppointmentStatus.ACCEPTED, AppointmentStatus.REJECTED))
        statuses = {a.pk: a.status for a in patient.get(reverse('patients:appointments')).context['appointments']}
        self.assertEqual(statuses, {first.pk: 'accepted', second.pk: 'rejected'})
        # The rejected slot is open to patients again.
        detail = patient.get(reverse('patients:professional-detail', args=[self.profile.pk]))
        self.assertEqual(detail.context['slots'], [slots[1]])

        # Cancelling an accepted visit needs a reason; the patient is told.
        self.client.post(reverse('professionals:cancel-appointment', args=[first.pk]), {'reason': ''})
        first.refresh_from_db()
        self.assertEqual(first.status, AppointmentStatus.ACCEPTED)
        self.client.post(reverse('professionals:cancel-appointment', args=[first.pk]), {'reason': 'Unwell today.'})
        first.refresh_from_db()
        self.assertEqual((first.status, first.cancelled_by), (AppointmentStatus.CANCELLED, 'professional'))
        self.assertContains(patient.get(reverse('patients:notifications')), 'Unwell today.')

    def test_professional_cannot_act_on_another_professionals_appointment(self):
        other = Client()
        self.admin_verifies(self.profile)
        self.admin_approves_affiliation_request(self.client, self.profile)
        service = HomeCareService.objects.get(name='Dressing changes')
        self.client.post(reverse('professionals:services'), {'services': [service.pk]})
        day = kampala_now().date() + timedelta(days=2)
        self.client.post(reverse('professionals:availability'),
                         {'date': day.isoformat(), 'start_time': '09:00', 'end_time': '10:00'})
        patient = Client()
        self.register_patient(patient)
        patient.post(reverse('patients:request-appointment', args=[self.profile.pk]), {
            'service': service.pk, 'slot': self.profile.availability_slots.get().pk, 'address': 'Plot 4',
            'district': 'Kampala', 'contact_number': '0712 345 678',
        })
        appointment = Appointment.objects.get()
        self.register_professional(other, email='other@example.com', registration_number='UNMC/555')
        response = other.post(reverse('professionals:accept-appointment', args=[appointment.pk]))
        self.assertEqual(response.status_code, 404)
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, AppointmentStatus.PENDING)
