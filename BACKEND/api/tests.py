"""
Tests for the JSON API used by the React frontend (client/).

The API reuses the forms and search of the old pages, so these tests check
that it gives the same answers, keeps the same access rules (session login,
CSRF, roles) and never exposes contact details.
"""

from django.contrib.auth import SESSION_KEY
from django.test import Client, override_settings
from django.urls import clear_url_caches, reverse

import config.urls
from accounts.models import User
from appointments.models import Appointment, AppointmentStatus
from appointments.services import accept_appointment
from notifications.models import Notification
from services.models import ServiceCategory
from patients.test_dashboard import PASSWORD, PatientDashboardTestCase, Practice, Title, service, tomorrow

SEARCH_URL = '/api/patient/professionals/'
DASHBOARD_URL = '/api/patient/dashboard/'
CATEGORIES_URL = '/api/service-categories/'
NOTIFICATIONS_URL = '/api/patient/notifications/'
APPOINTMENTS_URL = '/api/patient/appointments/'


class CsrfClientMixin:
    def csrf_client(self):
        """A test client that checks CSRF tokens, like a real browser session."""
        client = Client(enforce_csrf_checks=True)
        client.get('/api/auth/me/')  # sets the csrftoken cookie
        return client, client.cookies['csrftoken'].value


class MeTests(CsrfClientMixin, PatientDashboardTestCase):
    def test_signed_in_patient(self):
        self.notify(self.patient, 'Visit accepted')
        data = self.client.get('/api/auth/me/').json()
        self.assertTrue(data['authenticated'])
        self.assertEqual(data['user']['role'], User.Role.PATIENT)
        self.assertEqual(data['user']['full_name'], 'Amina Nakato')
        self.assertEqual(data['user']['dashboard_url'], reverse('patients:dashboard'))
        self.assertEqual(data['shell']['unread_notifications'], 1)

    def test_anonymous_visitor_gets_csrf_cookie_and_no_user(self):
        client = Client()
        response = client.get('/api/auth/me/')
        self.assertEqual(response.json(), {'authenticated': False, 'messages': []})
        self.assertIn('csrftoken', response.cookies)
        self.assertIn('no-cache', response['Cache-Control'])

    def test_waiting_messages_are_returned_once(self):
        client, token = self.csrf_client()
        client.force_login(self.patient)
        client.post('/api/auth/logout/', content_type='application/json', HTTP_X_CSRFTOKEN=token)
        first = client.get('/api/auth/me/').json()['messages']
        self.assertEqual(first, [{'level': 'success', 'text': 'You have been logged out.'}])
        self.assertEqual(client.get('/api/auth/me/').json()['messages'], [])

    def test_administrator_shell_has_sections_and_badges(self):
        self.client.force_login(self.reviewer)
        shell = self.client.get('/api/auth/me/').json()['shell']
        self.assertIn('verification', shell['sections'])
        self.assertIn('review_verification', shell['can'])
        self.assertIn('verification', shell['badges'])


class LoginTests(CsrfClientMixin, PatientDashboardTestCase):
    def setUp(self):
        super().setUp()
        self.client.logout()

    def test_form_is_described_like_the_login_page(self):
        fields = self.client.get('/api/auth/login/').json()['form']['fields']
        self.assertEqual(list(fields), ['username', 'password'])
        self.assertEqual(fields['username']['label'], 'Email address')
        self.assertEqual(fields['username']['type'], 'email')
        self.assertEqual(fields['username']['attrs']['class'], 'form-control')
        self.assertEqual(fields['username']['attrs']['autocomplete'], 'email')
        self.assertEqual(fields['password']['type'], 'password')
        self.assertTrue(fields['password']['required'])

    def test_login_starts_a_session_and_redirects_like_the_old_page(self):
        client, token = self.csrf_client()
        response = client.post('/api/auth/login/', {'username': 'amina@example.com', 'password': PASSWORD},
                               content_type='application/json', HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'redirect': reverse('accounts:dashboard')})
        self.assertEqual(int(client.session[SESSION_KEY]), self.patient.pk)

    def test_safe_next_is_followed_and_unsafe_next_is_ignored(self):
        client, token = self.csrf_client()
        data = {'username': 'amina@example.com', 'password': PASSWORD, 'next': '/patient/professionals/'}
        response = client.post('/api/auth/login/', data, content_type='application/json', HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.json()['redirect'], '/patient/professionals/')

        client, token = self.csrf_client()
        data['next'] = 'https://evil.example.com/'
        response = client.post('/api/auth/login/', data, content_type='application/json', HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.json()['redirect'], reverse('accounts:dashboard'))

    def test_wrong_password_returns_the_same_error_and_marks_nothing_signed_in(self):
        client, token = self.csrf_client()
        response = client.post('/api/auth/login/', {'username': 'amina@example.com', 'password': 'wrong'},
                               content_type='application/json', HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 400)
        form = response.json()['form']
        self.assertEqual(form['non_field_errors'],
                         ['The email address or password is incorrect. Please try again.'])
        self.assertEqual(form['fields']['username']['value'], 'amina@example.com')
        self.assertNotIn(SESSION_KEY, client.session)

    def test_missing_fields_are_marked_invalid(self):
        client, token = self.csrf_client()
        response = client.post('/api/auth/login/', {}, content_type='application/json', HTTP_X_CSRFTOKEN=token)
        fields = response.json()['form']['fields']
        self.assertEqual(fields['username']['errors'], ['This field is required.'])
        self.assertIn('is-invalid', fields['username']['attrs']['class'])
        self.assertEqual(fields['username']['attrs']['aria-describedby'], 'id_username_error')

    def test_login_and_logout_need_the_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post('/api/auth/login/', {'username': 'amina@example.com', 'password': PASSWORD},
                               content_type='application/json')
        self.assertEqual(response.status_code, 403)
        client.force_login(self.patient)
        self.assertEqual(client.post('/api/auth/logout/').status_code, 403)
        self.assertIn(SESSION_KEY, client.session)

    def test_signed_in_user_is_sent_on(self):
        self.client.force_login(self.patient)
        self.assertEqual(self.client.get('/api/auth/login/').json(), {'redirect': reverse('accounts:dashboard')})

    def test_inactive_user_cannot_log_in(self):
        self.patient.is_active = False
        self.patient.save()
        client, token = self.csrf_client()
        response = client.post('/api/auth/login/', {'username': 'amina@example.com', 'password': PASSWORD},
                               content_type='application/json', HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 400)

    def test_logout_ends_the_session(self):
        client, token = self.csrf_client()
        client.force_login(self.patient)
        response = client.post('/api/auth/logout/', content_type='application/json', HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.json(), {'redirect': reverse('home')})
        self.assertNotIn(SESSION_KEY, client.session)


class ProfessionalSearchApiTests(PatientDashboardTestCase):
    def setUp(self):
        super().setUp()
        self.akello = self.make_professional('Akello', services=('Dressing changes', 'Wound cleaning'))
        self.mugisha = self.make_professional(
            'Mugisha', title=Title.DOCTOR, district='Wakiso', practice=Practice.HOSPITAL_AFFILIATED,
            services=('Diabetes monitoring',), slots=0)
        self.make_professional('Hidden', verify=False)
        self.make_professional('Lapsed', expired=True)

    def search(self, **params):
        response = self.client.get(SEARCH_URL, params)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def names(self, **params):
        return [card['full_name'].split()[-1] for card in self.search(**params)['page']['results']]

    def test_access(self):
        self.client.logout()
        self.assertEqual(self.client.get(SEARCH_URL).status_code, 401)
        for user in (self.akello.user, User.objects.create_superuser(
                email='admin@example.com', password=PASSWORD, first_name='A', last_name='B')):
            self.client.force_login(user)
            self.assertEqual(self.client.get(SEARCH_URL).status_code, 403)

    def test_same_results_and_filters_as_the_old_page(self):
        self.assertEqual(self.names(), ['Akello', 'Mugisha'])
        self.assertEqual(self.names(service=service('Wound cleaning').pk), ['Akello'])
        self.assertEqual(self.names(district='wakiso'), ['Mugisha'])
        self.assertEqual(self.names(professional_title=Title.DOCTOR), ['Mugisha'])
        # practice_type is no longer a filter: the parameter is ignored.
        self.assertEqual(self.names(practice_type=Practice.INDEPENDENT), ['Akello', 'Mugisha'])
        self.assertEqual(self.names(available='on'), ['Akello'])
        self.assertEqual(self.names(available_date=tomorrow().isoformat()), ['Akello'])
        self.assertEqual(self.names(q='grace akello'), ['Akello'])
        self.assertEqual(self.names(q='nobody'), [])
        for params in ({}, {'district': 'wakiso'}, {'q': 'mugi', 'available': 'on'}):
            old = self.client.get(reverse('patients:professionals'), params).context['page']
            self.assertEqual(self.names(**params), [p.user.last_name for p in old])

    def test_card_has_the_old_card_details_and_no_contact_details(self):
        card = self.search(q='akello')['page']['results'][0]
        slot = self.first_slot(self.akello)
        self.assertEqual(card['initials'], 'GA')
        self.assertEqual(card['professional_title'], 'Nurse')
        self.assertNotIn('practice_type', card)
        self.assertEqual(card['next_slot']['start_time'], '09:00')
        self.assertEqual(card['next_slot']['date'], slot.date.strftime('%a ') + str(slot.date.day) + slot.date.strftime(' %b'))
        text = str(card)
        for private in ('@example.com', '+2567', 'REG/', 'Private practice address'):
            self.assertNotIn(private, text)
        self.assertNotIn('services', card)

    def test_badge_and_clear_flags(self):
        data = self.search(q='grace', district='Kampala', available='on', page=1)
        self.assertEqual(data['active_filter_count'], 2)
        self.assertTrue(data['filters_applied'])
        self.assertFalse(data['filters_open'])
        self.assertFalse(self.search(page=1)['filters_applied'])

    def test_invalid_filter_returns_errors_and_opens_the_panel(self):
        data = self.search(available_date='2000-01-01')
        self.assertIsNone(data['page'])
        self.assertTrue(data['filters_open'])
        self.assertEqual(data['form']['fields']['available_date']['errors'], ['Choose today or a future date.'])

    def test_form_matches_the_old_page_fields(self):
        fields = self.search()['form']['fields']
        self.assertEqual(list(fields), ['q', 'service', 'district', 'professional_title',
                                        'available', 'available_date', 'page', 'page_size'])
        self.assertEqual(fields['q']['attrs']['placeholder'], 'e.g. Grace Akello')
        self.assertEqual(fields['service']['choices'][0], {'value': '', 'label': 'All services'})
        self.assertIn('group', fields['service']['choices'][1])
        self.assertEqual(fields['available']['kind'], 'checkbox')
        self.assertEqual(fields['available_date']['type'], 'date')
        self.assertEqual(self.search(service=service('Wound cleaning').pk)['form']['fields']['service']['value'],
                         str(service('Wound cleaning').pk))


class DashboardApiTests(PatientDashboardTestCase):
    def test_access(self):
        self.client.logout()
        self.assertEqual(self.client.get(DASHBOARD_URL).status_code, 401)
        self.client.force_login(self.make_professional('Akello').user)
        self.assertEqual(self.client.get(DASHBOARD_URL).status_code, 403)

    def test_same_counts_and_visits_as_the_old_page_plus_completed(self):
        pro = self.make_professional('Akello', slots=4)
        slots = list(pro.availability_slots.order_by('date'))
        pending = self.book(pro, slot=slots[0])
        accepted = self.book(pro, slot=slots[1])
        accept_appointment(pro.user, accepted)
        done = self.book(pro, slot=slots[2])
        Appointment.objects.filter(pk=done.pk).update(status=AppointmentStatus.COMPLETED)
        self.book(self.make_professional('Opio'), patient=self.make_patient('other@example.com'))

        data = self.client.get(DASHBOARD_URL).json()
        self.assertTrue(data['has_profile'])
        self.assertEqual(data['stats'], {'upcoming': 1, 'pending': 1, 'completed': 1})
        old = self.client.get(reverse('patients:dashboard')).context
        self.assertEqual(data['stats'], old['stats'])
        self.assertEqual([v['id'] for v in data['next_visits']], [a.pk for a in old['next_visits']])
        self.assertEqual([v['id'] for v in data['next_visits']], [pending.pk, accepted.pk])

        row = data['next_visits'][0]
        self.assertEqual(row['service'], 'Dressing changes')
        self.assertEqual(row['professional'], 'Grace Akello')
        self.assertEqual((row['status'], row['status_label']), ('pending', 'Pending'))
        self.assertEqual(row['date'], slots[0].date.isoformat())
        self.assertEqual(row['day'], slots[0].date.strftime('%d'))
        self.assertEqual(row['month'], slots[0].date.strftime('%b'))
        self.assertEqual((row['start_time'], row['end_time']), ('09:00', '11:00'))
        self.assertEqual(row['location'], f'{pending.address}, {pending.district}')
        self.assertIn('no-cache', self.client.get(DASHBOARD_URL)['Cache-Control'])

    def test_patient_without_profile(self):
        self.client.force_login(self.make_patient('new@example.com', with_profile=False))
        data = self.client.get(DASHBOARD_URL).json()
        self.assertEqual(data, {'has_profile': False, 'stats': {'upcoming': 0, 'pending': 0, 'completed': 0},
                                'next_visits': []})


class ServiceCategoriesApiTests(PatientDashboardTestCase):
    def test_public_and_same_catalogue_as_the_old_pages(self):
        self.client.logout()
        response = self.client.get(CATEGORIES_URL)
        self.assertEqual(response.status_code, 200)
        self.assertIn('no-cache', response['Cache-Control'])
        categories = response.json()['categories']
        self.assertEqual([c['name'] for c in categories],
                         list(ServiceCategory.objects.active().values_list('name', flat=True)))
        self.assertEqual(len(categories), 9)

        self.client.force_login(self.patient)
        old = self.client.get(reverse('patients:find-healthcare')).context['categories']
        for mine, theirs in zip(categories, old):
            self.assertEqual(mine['id'], theirs.pk)
            self.assertEqual(mine['icon'], theirs.icon)
            self.assertEqual([s['id'] for s in mine['services']], [s.pk for s in theirs.active_services])
        dressing = next(c for c in categories if c['name'] == 'Wound Care and Dressing')
        self.assertEqual(dressing['icon'], 'bi-bandaid')
        self.assertIn(service('Dressing changes').pk, [s['id'] for s in dressing['services']])

    def test_inactive_category_is_hidden_and_description_is_truncated(self):
        ServiceCategory.objects.filter(name='Injections').update(is_active=False)
        ServiceCategory.objects.filter(name='Postpartum Care').update(description=' '.join(['word'] * 30))
        categories = self.client.get(CATEGORIES_URL).json()['categories']
        self.assertNotIn('Injections', [c['name'] for c in categories])
        postpartum = next(c for c in categories if c['name'] == 'Postpartum Care')
        self.assertEqual(postpartum['description'], ' '.join(['word'] * 22) + '…')


class NotificationsApiTests(PatientDashboardTestCase):
    def test_access(self):
        self.client.logout()
        self.assertEqual(self.client.get(NOTIFICATIONS_URL).status_code, 401)
        self.client.force_login(self.make_professional('Akello').user)
        self.assertEqual(self.client.get(NOTIFICATIONS_URL).status_code, 403)

    def test_own_notifications_with_appointment_summary_and_unread_filter(self):
        pro = self.make_professional('Akello')
        appointment = self.book(pro)  # sends "Appointment request submitted" to the patient
        accept_appointment(pro.user, appointment)
        self.notify(self.patient, 'Old news', is_read=True)
        self.notify(self.make_patient('other@example.com'), 'Not mine')

        data = self.client.get(NOTIFICATIONS_URL).json()
        mine = Notification.objects.filter(recipient=self.patient)
        self.assertEqual(data['unread_count'], mine.filter(is_read=False).count())
        self.assertEqual([n['id'] for n in data['page']['results']], list(mine.values_list('pk', flat=True)))
        self.assertNotIn('Not mine', [n['title'] for n in data['page']['results']])

        # notify() also uses the accepted type, so pick the one linked to the appointment.
        accepted = next(n for n in data['page']['results']
                        if n['type'] == 'appointment_accepted' and n['appointment'])
        self.assertFalse(accepted['is_read'])
        self.assertEqual(accepted['appointment']['id'], appointment.pk)
        self.assertEqual(accepted['appointment']['professional'], 'Grace Akello')
        self.assertEqual(accepted['appointment']['service'], 'Dressing changes')
        self.assertTrue(accepted['appointment']['when'].endswith(', 09:00'))
        self.assertNotIn('Kampala', accepted['appointment']['when'])

        unread = self.client.get(NOTIFICATIONS_URL, {'show': 'unread'}).json()
        self.assertTrue(unread['show_unread'])
        self.assertTrue(all(not n['is_read'] for n in unread['page']['results']))

    def test_marking_read_through_the_page_endpoint_with_the_csrf_header(self):
        note = self.notify(self.patient, 'Hello')
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.patient)
        client.get('/api/auth/me/')
        token = client.cookies['csrftoken'].value
        response = client.post(reverse('patients:notification-read', args=[note.pk]), HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 302)
        note.refresh_from_db()
        self.assertTrue(note.is_read)
        self.assertEqual(client.get(NOTIFICATIONS_URL).json()['unread_count'], 0)


class AppointmentsApiTests(PatientDashboardTestCase):
    def test_access(self):
        self.client.logout()
        self.assertEqual(self.client.get(APPOINTMENTS_URL).status_code, 401)
        self.client.force_login(self.make_professional('Akello').user)
        self.assertEqual(self.client.get(APPOINTMENTS_URL).status_code, 403)

    def test_same_list_and_filter_as_the_old_page_with_lifecycle_details(self):
        pro = self.make_professional('Akello', slots=3)
        slots = list(pro.availability_slots.order_by('date'))
        pending = self.book(pro, slot=slots[0])
        accepted_then_cancelled = self.book(pro, slot=slots[1])
        accept_appointment(pro.user, accepted_then_cancelled)
        self.client.post(reverse('patients:cancel-appointment', args=[accepted_then_cancelled.pk]), {'reason': 'Travelling'})
        cancelled_while_pending = self.book(pro, slot=slots[2])
        self.client.post(reverse('patients:cancel-appointment', args=[cancelled_while_pending.pk]))
        self.book(self.make_professional('Opio'), patient=self.make_patient('other@example.com'))

        data = self.client.get(APPOINTMENTS_URL).json()
        old = self.client.get(reverse('patients:appointments')).context['appointments']
        self.assertEqual([a['id'] for a in data['appointments']], [a.pk for a in old])
        by_id = {a['id']: a for a in data['appointments']}
        self.assertEqual(by_id[pending.pk]['status'], 'pending')
        self.assertTrue(by_id[pending.pk]['is_active'])
        self.assertTrue(by_id[accepted_then_cancelled.pk]['was_accepted'])
        self.assertEqual(by_id[accepted_then_cancelled.pk]['cancelled_by'], 'patient')
        self.assertEqual(by_id[accepted_then_cancelled.pk]['cancellation_reason'], 'Travelling')
        self.assertFalse(by_id[cancelled_while_pending.pk]['was_accepted'])
        self.assertEqual(by_id[pending.pk]['start_time'], '09:00')
        self.assertIn('09:00–11:00', by_id[pending.pk]['when'])

        filtered = self.client.get(APPOINTMENTS_URL, {'status': 'pending'}).json()
        self.assertEqual(filtered['status'], 'pending')
        self.assertEqual([a['id'] for a in filtered['appointments']], [pending.pk])
        self.assertEqual(self.client.get(APPOINTMENTS_URL, {'status': 'nonsense'}).json()['status'], '')

    def test_patient_without_profile(self):
        self.client.force_login(self.make_patient('new@example.com', with_profile=False))
        self.assertTrue(self.client.get(APPOINTMENTS_URL).json()['needs_profile'])


class ReactServingTests(PatientDashboardTestCase):
    """With REACT_FRONTEND on, React answers the migrated pages but never /admin/, /api/ or /static/."""

    def setUp(self):
        super().setUp()
        self.addCleanup(self._reload_urls)

    def _reload_urls(self):
        import importlib
        importlib.reload(config.urls)
        clear_url_caches()

    def _enable(self, tmp_dir):
        import importlib
        from pathlib import Path
        (Path(tmp_dir) / 'index.html').write_text('<div id="root">REACT</div>', encoding='utf-8')
        importlib.reload(config.urls)
        clear_url_caches()

    def test_react_pages_and_reserved_paths(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp, \
                override_settings(REACT_FRONTEND=True, REACT_BUILD_DIR=Path(tmp), ROOT_URLCONF='config.urls'):
            self._enable(tmp)
            for url in ('/', '/accounts/login/', '/patient/dashboard/', '/patient/find-healthcare/',
                        '/patient/notifications/', '/patient/professionals/', '/patient/appointments/',
                        '/patient/professionals/1/', '/patient/professionals/1/request/',
                        '/patient/payments/756ac553-1234-4abc-8def-0123456789ab/',
                        '/patient/appointments/1/chat/'):
                response = self.client.get(url)
                self.assertContains(response, 'REACT', status_code=200)
            # Not migrated yet: still the Django page.
            self.assertTemplateUsed(self.client.get(reverse('patients:profile')), 'patients/profile.html')
            # Unknown paths go to React's not-found page with status 404.
            self.assertContains(self.client.get('/no-such-page/'), 'REACT', status_code=404)
            # Reserved paths are never swallowed by the catch-all.
            for url in ('/admin/', '/api/no-such-endpoint/', '/static/no-such-file.css', '/media/x.png'):
                self.assertNotContains(self.client.get(url), 'REACT', status_code=self.client.get(url).status_code)
            self.assertEqual(self.client.get('/api/auth/me/').status_code, 200)
            self.assertEqual(self.client.get('/admin/login/').status_code, 200)

    def test_old_pages_answer_when_react_is_off(self):
        self.assertTemplateUsed(self.client.get(reverse('patients:professionals')), 'patients/professional_search.html')
