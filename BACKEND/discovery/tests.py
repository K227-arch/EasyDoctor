from datetime import date, time, timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from availability.models import AvailabilitySlot, kampala_now
from hospitals.models import Hospital, HospitalAffiliation
from hospitals.testing import approve_affiliation
from professionals.models import ProfessionalProfile
from services.models import HomeCareService, ProfessionalService
from verification.models import OFFICIAL_PORTAL_URL, VerificationStatus

from .search import eligible_professionals, search_professionals

User = get_user_model()
Title = ProfessionalProfile.ProfessionalTitle
Practice = ProfessionalProfile.PracticeType
SEARCH_URL = reverse('discovery:professional-search')

# All users, profiles, hospitals and slots exist only in the temporary test
# database. Users have no password (hashing is slow); tests use force_login.

_counter = iter(range(1000, 100000))


def make_user(email, **extra):
    extra.setdefault('first_name', 'Test')
    extra.setdefault('last_name', 'User')
    return User.objects.create_user(email, None, **extra)


def make_reviewer():
    user = make_user('reviewer@example.com', role=User.Role.ADMINISTRATOR, is_staff=True)
    user.user_permissions.add(Permission.objects.get(codename='review_professionalverification'))
    return User.objects.get(pk=user.pk)


def service(name):
    return HomeCareService.objects.get(name=name)


def tomorrow():
    return kampala_now().date() + timedelta(days=1)


class DiscoveryTestCase(TestCase):
    def setUp(self):
        self.reviewer = make_reviewer()
        self.patient = make_user('patient@example.com', role=User.Role.PATIENT)
        self.client.force_login(self.patient)

    def make_professional(self, last_name, *, title=Title.NURSE, district='Kampala',
                          practice=Practice.INDEPENDENT, services=('Dressing changes',),
                          verify=True, slot_on=None, affiliated=True, **verify_extra):
        """affiliated: give them an approved hospital affiliation (needed to be discoverable)."""
        n = next(_counter)
        user = make_user(f'{last_name.lower()}{n}@example.com', last_name=last_name,
                         role=User.Role.HEALTHCARE_PROFESSIONAL, phone_number='+256700000001')
        profile = ProfessionalProfile.objects.create(
            user=user, professional_title=title, registration_number=f'REG/{n}',
            professional_council=ProfessionalProfile.ProfessionalCouncil.UNMC,
            qualification='Diploma in Nursing', years_of_experience=6, district=district,
            practice_type=practice, address='Plot 1, Private Road',
        )
        for name in services:
            ProfessionalService.objects.create(professional=profile, service=service(name))
        if affiliated:
            approve_affiliation(profile)
        if verify:
            self.decide(profile, VerificationStatus.VERIFIED, **verify_extra)
        if slot_on:
            AvailabilitySlot.objects.create(
                professional=profile, date=slot_on, start_time=time(9), end_time=time(11),
            )
        return profile

    def decide(self, profile, status, **extra):
        record = profile.verification_records.get(status=VerificationStatus.PENDING)
        return record.record_decision(
            status=status, checked_by=self.reviewer,
            source_reference=f'{OFFICIAL_PORTAL_URL} - searched by registration number',
            notes='Checked.', **extra,
        )

    def search(self, **params):
        response = self.client.get(SEARCH_URL, params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def names(self, **params):
        return [r['name'] for r in self.search(**params)['results']]


class FilterTests(DiscoveryTestCase):
    def setUp(self):
        super().setUp()
        self.amina = self.make_professional(
            'Amina', services=('Dressing changes', 'Wound cleaning'), slot_on=tomorrow())
        self.brian = self.make_professional(
            'Brian', title=Title.DOCTOR, district='Wakiso', practice=Practice.HOSPITAL_AFFILIATED,
            services=('Diabetes monitoring',), slot_on=tomorrow() + timedelta(days=2))
        self.carol = self.make_professional(
            'Carol', title=Title.MIDWIFE, services=('Breastfeeding support', 'Dressing changes'))

    def test_no_filters_lists_all_eligible_alphabetically(self):
        self.assertEqual(self.names(), ['Test Amina', 'Test Brian', 'Test Carol'])

    def test_search_by_service(self):
        self.assertEqual(self.names(service=service('Dressing changes').pk), ['Test Amina', 'Test Carol'])
        self.assertEqual(self.names(service=service('Diabetes monitoring').pk), ['Test Brian'])

    def test_search_by_district_ignores_case_and_spaces(self):
        self.assertEqual(self.names(district='  wakiso '), ['Test Brian'])
        self.assertEqual(self.names(district='KAMPALA'), ['Test Amina', 'Test Carol'])

    def test_filter_by_professional_category(self):
        self.assertEqual(self.names(professional_title=Title.MIDWIFE), ['Test Carol'])
        self.assertEqual(self.names(professional_title=Title.DOCTOR), ['Test Brian'])

    def test_practice_type_is_not_a_filter(self):
        # The legacy practice_type value says nothing reliable about hospital
        # affiliation, so it is ignored rather than filtered on.
        everyone = ['Test Amina', 'Test Brian', 'Test Carol']
        self.assertEqual(self.names(practice_type=Practice.HOSPITAL_AFFILIATED), everyone)
        self.assertEqual(self.names(practice_type='x'), everyone)
        self.assertNotIn('practice_type', self.search()['filters'])

    def test_filter_by_availability(self):
        self.assertEqual(self.names(available='true'), ['Test Amina', 'Test Brian'])
        self.assertEqual(self.names(available_date=str(tomorrow())), ['Test Amina'])
        self.assertEqual(self.names(available='false'), ['Test Amina', 'Test Brian', 'Test Carol'])

    def test_unavailable_or_ended_slots_do_not_count(self):
        AvailabilitySlot.objects.filter(professional=self.amina).update(is_available=False)
        self.assertEqual(self.names(available='true'), ['Test Brian'])
        with mock.patch('availability.models.kampala_now',
                        return_value=kampala_now() + timedelta(days=10)):
            self.assertEqual(list(search_professionals(available=True)), [])

    def test_combined_filters(self):
        dressing = service('Dressing changes').pk
        self.assertEqual(self.names(service=dressing, district='Kampala', available='true'),
                         ['Test Amina'])
        self.assertEqual(self.names(service=dressing, professional_title=Title.MIDWIFE), ['Test Carol'])
        self.assertEqual(self.names(service=dressing, district='Wakiso'), [])

    def test_no_matches(self):
        data = self.search(district='Gulu')
        self.assertEqual((data['count'], data['results'], data['num_pages']), (0, [], 1))
        self.assertEqual(data['message'], 'No verified professionals match these filters.')

    def test_invalid_filters_rejected(self):
        bad = [{'service': 999999}, {'professional_title': 'surgeon'},
               {'available_date': '2000-01-01'}, {'available_date': 'soon'},
               {'page': 0}, {'page_size': 500}]
        for params in bad:
            with self.subTest(params=params):
                response = self.client.get(SEARCH_URL, params)
                self.assertEqual(response.status_code, 400)
                self.assertIn('errors', response.json())

    def test_inactive_service_cannot_be_searched_and_is_not_listed(self):
        wound = service('Wound cleaning')
        wound.is_active = False
        wound.save()
        self.assertEqual(self.client.get(SEARCH_URL, {'service': wound.pk}).status_code, 400)
        amina = self.search(district='Kampala')['results'][0]
        self.assertEqual([s['name'] for s in amina['services']], ['Dressing changes'])


class EligibilityTests(DiscoveryTestCase):
    def test_unverified_pending_professional_excluded(self):
        self.make_professional('Pending', verify=False, slot_on=tomorrow())
        self.assertEqual(self.names(), [])

    def test_rejected_professional_excluded(self):
        pro = self.make_professional('Rejected', verify=False)
        self.decide(pro, VerificationStatus.REJECTED)
        self.assertEqual(self.names(), [])

    def test_under_review_professional_excluded(self):
        pro = self.make_professional('Review', verify=False)
        self.decide(pro, VerificationStatus.UNDER_REVIEW)
        self.assertEqual(self.names(), [])

    def test_expired_verification_excluded(self):
        pro = self.make_professional('Expired')
        pro.verification_records.get(status=VerificationStatus.VERIFIED).mark_expired()
        self.assertEqual(self.names(), [])

    def test_licence_expiry_date_passed_excluded(self):
        self.make_professional('Lapsing', licence_expiry_date=tomorrow())
        self.assertEqual(self.names(), ['Test Lapsing'])
        # Still marked Verified, but the licence date has now passed.
        with mock.patch('django.utils.timezone.localdate', return_value=tomorrow() + timedelta(days=1)):
            self.assertFalse(eligible_professionals().exists())

    def test_changed_registration_number_excluded_until_reverified(self):
        pro = self.make_professional('Changed')
        pro.registration_number = 'NEW/1'
        pro.save()
        self.assertEqual(self.names(), [])

    def test_inactive_account_excluded(self):
        pro = self.make_professional('Inactive')
        pro.user.is_active = False
        pro.user.save()
        self.assertEqual(self.names(), [])

    def test_professional_without_active_services_excluded(self):
        self.make_professional('Noservices', services=())
        pro = self.make_professional('Deactivated', services=('Wound cleaning',))
        self.assertEqual(self.names(), ['Test Deactivated'])
        service('Wound cleaning').category.services.update(is_active=False)
        self.assertEqual(self.names(), [])
        self.assertTrue(pro.service_assignments.exists())  # kept, just not active

    def test_incomplete_profile_excluded(self):
        pro = self.make_professional('Incomplete')
        ProfessionalProfile.objects.filter(pk=pro.pk).update(qualification='')  # bypasses validation
        self.assertEqual(self.names(), [])

    def test_hospital_affiliation_is_not_verification(self):
        pro = self.make_professional('Affiliated', verify=False,
                                     practice=Practice.HOSPITAL_AFFILIATED)
        hospital = Hospital.objects.create(
            name='Test Hospital', facility_type=Hospital.FacilityType.GENERAL_HOSPITAL,
            email='info@hospital.example.com', phone_number='+256414000000',
            district='Kampala', address='Hospital Road',
        )
        hospital.approve()
        HospitalAffiliation.objects.create(
            hospital=hospital, professional=pro, position='Nurse',
            start_date=date(2020, 1, 1),
        ).approve()
        self.assertEqual(self.names(), [])


class ResultContentTests(DiscoveryTestCase):
    def setUp(self):
        super().setUp()
        self.pro = self.make_professional(
            'Nakato', practice=Practice.HOSPITAL_AFFILIATED, affiliated=False,  # its own, below
            services=('Newborn wellbeing checks', 'Dressing changes'),
            licence_expiry_date=date(2099, 12, 31),
        )
        hospital = Hospital.objects.create(
            name='Mengo Test Hospital', facility_type=Hospital.FacilityType.GENERAL_HOSPITAL,
            email='info@mengo.example.com', phone_number='+256414000001',
            district='Kampala', address='Mengo',
        )
        hospital.approve()
        HospitalAffiliation.objects.create(
            hospital=hospital, professional=self.pro, position='Senior Nurse',
            department='Maternity', start_date=date(2020, 1, 1),
        ).approve()
        pending_hospital = Hospital.objects.create(
            name='Pending Clinic', facility_type=Hospital.FacilityType.CLINIC,
            email='info@pending.example.com', phone_number='+256414000002',
            district='Kampala', address='Somewhere',
        )
        HospitalAffiliation.objects.create(
            hospital=pending_hospital, professional=self.pro, position='Nurse',
            start_date=date(2021, 1, 1),
        )
        day = tomorrow()
        for hour, available in ((9, True), (12, False), (14, True)):
            AvailabilitySlot.objects.create(
                professional=self.pro, date=day, start_time=time(hour),
                end_time=time(hour + 1), is_available=available,
            )

    def test_result_fields(self):
        result = self.search()['results'][0]
        self.assertEqual(result['name'], 'Test Nakato')
        self.assertIsNone(result['profile_picture_url'])
        self.assertEqual(result['professional_title'], {'value': 'nurse', 'label': 'Nurse'})
        self.assertEqual(result['qualification'], 'Diploma in Nursing')
        self.assertEqual(result['years_of_experience'], 6)
        self.assertEqual(result['district'], 'Kampala')
        self.assertNotIn('practice_type', result)
        self.assertEqual(result['verification']['status'], 'verified')
        self.assertEqual(result['verification']['licence_expiry_date'], '2099-12-31')
        # Only the approved affiliation with an approved hospital is shown.
        self.assertEqual([a['hospital'] for a in result['hospital_affiliations']], ['Mengo Test Hospital'])
        self.assertEqual(result['hospital_affiliations'][0]['department'], 'Maternity')
        # Services in catalogue order, with their category.
        self.assertEqual([s['name'] for s in result['services']],
                         ['Dressing changes', 'Newborn wellbeing checks'])
        self.assertEqual(result['services'][1]['category']['name'], 'Postpartum Care')
        # Only open slots.
        self.assertEqual([(s['start_time'], s['end_time']) for s in result['available_slots']],
                         [('09:00', '10:00'), ('14:00', '15:00')])

    def test_private_details_not_exposed(self):
        body = self.client.get(SEARCH_URL).content.decode()
        for private in (self.pro.user.email, '+256700000001', self.pro.registration_number,
                        'Private Road', 'rating', 'price', 'review'):
            self.assertNotIn(private, body)

    def test_profile_picture_url(self):
        ProfessionalProfile.objects.filter(pk=self.pro.pk).update(
            profile_picture='professionals/profile_pictures/abc.png')
        url = self.search()['results'][0]['profile_picture_url']
        self.assertTrue(url.startswith('http://testserver/'))
        self.assertTrue(url.endswith('abc.png'))

    def test_available_date_limits_listed_slots(self):
        later = tomorrow() + timedelta(days=3)
        AvailabilitySlot.objects.create(professional=self.pro, date=later,
                                        start_time=time(8), end_time=time(9))
        slots = self.search(available_date=str(later))['results'][0]['available_slots']
        self.assertEqual([s['date'] for s in slots], [str(later)])

    def test_detail_endpoint(self):
        url = reverse('discovery:professional-detail', args=[self.pro.pk])
        self.assertEqual(self.client.get(url).json()['name'], 'Test Nakato')
        unverified = self.make_professional('Hidden', verify=False)
        url = reverse('discovery:professional-detail', args=[unverified.pk])
        self.assertEqual(self.client.get(url).status_code, 404)


class PaginationAndQueryTests(DiscoveryTestCase):
    def test_pagination(self):
        for name in ('Aa', 'Bb', 'Cc'):
            self.make_professional(name)
        first = self.search(page_size=2)
        self.assertEqual((first['count'], first['num_pages'], first['next_page']), (3, 2, 2))
        self.assertEqual(len(first['results']), 2)
        second = self.search(page_size=2, page=2)
        self.assertEqual([r['name'] for r in second['results']], ['Test Cc'])
        self.assertIsNone(second['next_page'])
        self.assertEqual(self.client.get(SEARCH_URL, {'page_size': 2, 'page': 3}).status_code, 404)

    def test_query_count_does_not_grow_with_results(self):
        def count_queries():
            with CaptureQueriesContext(connection) as ctx:
                self.search(available='true')
            return len(ctx)

        self.make_professional('One', slot_on=tomorrow())
        few = count_queries()
        for name in ('Two', 'Three', 'Four', 'Five'):
            self.make_professional(name, slot_on=tomorrow(), services=('Dressing changes', 'Wound cleaning'))
        self.assertEqual(count_queries(), few)


class AccessTests(DiscoveryTestCase):
    def setUp(self):
        super().setUp()
        self.pro = self.make_professional('Owner')

    def test_anonymous_must_sign_in(self):
        self.client.logout()
        self.assertEqual(self.client.get(SEARCH_URL).status_code, 401)

    def test_professionals_without_staff_access_refused(self):
        self.client.force_login(self.pro.user)
        self.assertEqual(self.client.get(SEARCH_URL).status_code, 403)

    def test_staff_can_search(self):
        self.client.force_login(self.reviewer)
        self.assertEqual(self.client.get(SEARCH_URL).status_code, 200)

    def test_read_only(self):
        detail = reverse('discovery:professional-detail', args=[self.pro.pk])
        for url in (SEARCH_URL, detail):
            for method in ('post', 'put', 'patch', 'delete'):
                with self.subTest(url=url, method=method):
                    response = getattr(self.client, method)(url, {'qualification': 'Hacked'})
                    self.assertEqual(response.status_code, 405)
        self.pro.refresh_from_db()
        self.assertEqual(self.pro.qualification, 'Diploma in Nursing')
