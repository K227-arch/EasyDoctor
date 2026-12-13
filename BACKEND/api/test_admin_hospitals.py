"""
Tests for the hospital management API used by the React administrator
dashboard (api/admin_hospital_views.py). All records exist only in the
temporary test database.
"""

import csv
import io
from datetime import date

from django.contrib.admin.models import ADDITION, CHANGE, LogEntry
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase

from accounts.models import User
from hospitals import importer
from hospitals.models import ApprovalStatus, Hospital, HospitalAffiliation
from hospitals.test_importer import GOOD, HEADER
from professionals.eligibility import check_eligibility
from professionals.models import ProfessionalProfile
from services.models import HomeCareService, ProfessionalService
from verification.models import OFFICIAL_PORTAL_URL, VerificationStatus

BASE = '/api/administration/hospitals/'
PASSWORD = 'Sunrise-Clinic-2026!'

HOSPITAL = {
    'name': 'Kira Health Centre IV', 'facility_type': 'health_centre_iv', 'registration_number': 'HC/2024/17',
    'district': 'Wakiso', 'address': 'Kira Road', 'phone_number': '0414 123 456',
    'email': 'Info@Kira.example', 'website': '', 'latitude': '0.3976', 'longitude': '32.639',
    'description': '',
}


def make_admin(email='admin@example.com', perms=None, superuser=False):
    """An administrator (role + staff) with these hospitals.* permissions, or a superuser."""
    if superuser:
        return User.objects.create_superuser(email, PASSWORD, first_name='Ada', last_name='Admin')
    user = User.objects.create_user(email, PASSWORD, first_name='Ada', last_name='Admin',
                                    role=User.Role.ADMINISTRATOR, is_staff=True)
    for codename in perms or ():
        user.user_permissions.add(Permission.objects.get(codename=codename, content_type__app_label='hospitals'))
    return User.objects.get(pk=user.pk)


def make_hospital(name='Mengo Hospital', status=ApprovalStatus.PENDING, **extra):
    data = {'facility_type': Hospital.FacilityType.GENERAL_HOSPITAL, 'district': 'Kampala',
            'email': 'info@mengo.example', 'phone_number': '+256414000001', 'address': 'Mengo Hill'}
    data.update(extra)
    return Hospital.objects.create(name=name, status=status, **data)


def csv_upload(body, header=HEADER):
    return SimpleUploadedFile('hospitals.csv', (header + body).encode(), content_type='text/csv')


class HospitalApiTestCase(TestCase):
    def setUp(self):
        self.admin = make_admin(superuser=True)
        self.client.force_login(self.admin)

    def as_user(self, user):
        client = Client()
        client.force_login(user)
        return client


class AccessTests(HospitalApiTestCase):
    def test_visitors_get_401_and_other_roles_403(self):
        hospital = make_hospital()
        urls = [BASE, f'{BASE}form/', f'{BASE}{hospital.pk}/', f'{BASE}import/template/']
        for url in urls:
            self.assertEqual(Client().get(url).status_code, 401, url)
        patient = User.objects.create_user('p@example.com', PASSWORD, first_name='P', last_name='T',
                                           role=User.Role.PATIENT)
        professional = User.objects.create_user('d@example.com', PASSWORD, first_name='D', last_name='R',
                                                role=User.Role.HEALTHCARE_PROFESSIONAL)
        no_section = make_admin('nosection@example.com')  # administrator without hospitals.view_hospital
        not_staff = User.objects.create_user('ns@example.com', PASSWORD, first_name='N', last_name='S',
                                             role=User.Role.ADMINISTRATOR)
        for user in (patient, professional, no_section, not_staff):
            client = self.as_user(user)
            for url in urls:
                self.assertEqual(client.get(url).status_code, 403, (user.email, url))
            self.assertEqual(client.post(BASE, HOSPITAL, content_type='application/json').status_code, 403)
            self.assertEqual(client.post(f'{BASE}{hospital.pk}/review/', {'action': 'approve'},
                                         content_type='application/json').status_code, 403)
            self.assertEqual(client.post(f'{BASE}import/', {'file': csv_upload(GOOD)}).status_code, 403)
        hospital.refresh_from_db()
        self.assertEqual(hospital.status, ApprovalStatus.PENDING)
        self.assertEqual(Hospital.objects.count(), 1)

    def test_each_action_needs_its_own_permission(self):
        hospital = make_hospital()
        viewer = self.as_user(make_admin('viewer@example.com', ['view_hospital']))
        self.assertEqual(viewer.get(BASE).status_code, 200)
        self.assertEqual(viewer.get(BASE).json()['can'],
                         {'add_hospital': False, 'change_hospital': False, 'review_hospital': False,
                          'review_affiliation': False})
        self.assertEqual(viewer.post(BASE, HOSPITAL, content_type='application/json').status_code, 403)
        self.assertEqual(viewer.get(f'{BASE}form/').status_code, 403)
        self.assertEqual(viewer.put(f'{BASE}{hospital.pk}/', HOSPITAL, content_type='application/json').status_code, 403)
        self.assertEqual(viewer.post(f'{BASE}{hospital.pk}/review/', {'action': 'approve'},
                                     content_type='application/json').status_code, 403)
        self.assertEqual(viewer.post(f'{BASE}import/preview/', {'file': csv_upload(GOOD)}).status_code, 403)
        self.assertEqual(viewer.post(f'{BASE}import/', {'file': csv_upload(GOOD)}).status_code, 403)

        adder = self.as_user(make_admin('adder@example.com', ['view_hospital', 'add_hospital']))
        self.assertEqual(adder.post(BASE, HOSPITAL, content_type='application/json').status_code, 201)
        self.assertEqual(adder.post(f'{BASE}{hospital.pk}/review/', {'action': 'approve'},
                                    content_type='application/json').status_code, 403)

        reviewer = self.as_user(make_admin('reviewer@example.com', ['view_hospital', 'review_hospital']))
        self.assertEqual(reviewer.post(f'{BASE}{hospital.pk}/review/', {'action': 'approve'},
                                       content_type='application/json').status_code, 200)
        hospital.refresh_from_db()
        self.assertEqual(hospital.status, ApprovalStatus.APPROVED)

    def test_changes_need_a_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        self.assertEqual(client.post(BASE, HOSPITAL, content_type='application/json').status_code, 403)
        self.assertFalse(Hospital.objects.exists())


class CreateTests(HospitalApiTestCase):
    def test_manual_creation_is_pending_and_logged(self):
        response = self.client.post(BASE, {**HOSPITAL, 'status': 'approved'}, content_type='application/json')
        self.assertEqual(response.status_code, 201)
        hospital = Hospital.objects.get(pk=response.json()['id'])
        self.assertEqual(hospital.status, ApprovalStatus.PENDING)
        self.assertEqual((hospital.email, hospital.phone_number, hospital.registration_number),
                         ('info@kira.example', '+256414123456', 'HC/2024/17'))
        entry = LogEntry.objects.get(object_id=str(hospital.pk))
        self.assertEqual((entry.user, entry.action_flag), (self.admin, ADDITION))

    def test_form_describes_the_fields_without_status(self):
        fields = self.client.get(f'{BASE}form/').json()['form']['fields']
        self.assertEqual(list(fields), ['name', 'facility_type', 'registration_number', 'district', 'address',
                                        'phone_number', 'email', 'website', 'latitude', 'longitude', 'description'])
        self.assertEqual(fields['registration_number']['label'], 'Official registration number')
        self.assertFalse(fields['website']['required'])

    def test_invalid_input_returns_field_errors(self):
        response = self.client.post(BASE, {**HOSPITAL, 'name': '', 'facility_type': 'castle', 'email': 'x',
                                           'phone_number': '12', 'latitude': '1', 'longitude': ''},
                                    content_type='application/json')
        self.assertEqual(response.status_code, 400)
        form = response.json()['form']
        for name in ('name', 'facility_type', 'email', 'phone_number'):
            self.assertTrue(form['fields'][name]['errors'], name)
        self.assertFalse(Hospital.objects.exists())

    def test_duplicates_are_refused(self):
        make_hospital('Kira Health Centre IV', district='wakiso')
        response = self.client.post(BASE, {**HOSPITAL, 'registration_number': ''}, content_type='application/json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('already exists in this district', str(response.json()['form']))
        make_hospital('Other', registration_number='HC/2024/17')
        response = self.client.post(BASE, {**HOSPITAL, 'name': 'New name'}, content_type='application/json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('registration number already exists', str(response.json()['form']))
        self.assertEqual(Hospital.objects.count(), 2)


class ListAndDetailTests(HospitalApiTestCase):
    def setUp(self):
        super().setUp()
        self.mengo = make_hospital('Mengo Hospital', ApprovalStatus.APPROVED, registration_number='GH/001')
        self.gulu = make_hospital('Gulu Clinic', ApprovalStatus.PENDING, district='Gulu',
                                  facility_type=Hospital.FacilityType.CLINIC)
        self.lira = make_hospital('Lira Centre', ApprovalStatus.REJECTED, district='Lira',
                                  facility_type=Hospital.FacilityType.HEALTH_CENTRE_III)

    def names(self, **params):
        return [h['name'] for h in self.client.get(BASE, params).json()['page']['results']]

    def test_list_search_and_filters(self):
        self.assertEqual(self.names(), ['Gulu Clinic', 'Lira Centre', 'Mengo Hospital'])
        self.assertEqual(self.names(q='mengo'), ['Mengo Hospital'])
        self.assertEqual(self.names(q='GH/001'), ['Mengo Hospital'])
        self.assertEqual(self.names(district=' GULU '), ['Gulu Clinic'])
        self.assertEqual(self.names(facility_type='health_centre_iii'), ['Lira Centre'])
        self.assertEqual(self.names(status='pending'), ['Gulu Clinic'])
        self.assertEqual(self.names(status='approved', district='Gulu'), [])
        self.assertEqual(self.names(status='nonsense'), ['Gulu Clinic', 'Lira Centre', 'Mengo Hospital'])
        data = self.client.get(BASE).json()
        self.assertEqual({s['value']: s['count'] for s in data['status_counts']},
                         {'pending': 1, 'approved': 1, 'rejected': 1})
        self.assertEqual(data['districts'], ['Gulu', 'Kampala', 'Lira'])

    def test_professional_counts(self):
        for n, status in enumerate((ApprovalStatus.APPROVED, ApprovalStatus.APPROVED, ApprovalStatus.PENDING,
                                    ApprovalStatus.REJECTED)):
            user = User.objects.create_user(f'doc{n}@example.com', None, first_name='D', last_name=f'R{n}',
                                            role=User.Role.HEALTHCARE_PROFESSIONAL)
            pro = ProfessionalProfile.objects.create(
                user=user, professional_title='doctor', registration_number=f'UMDPC/{n}00',
                professional_council='umdpc', qualification='MBChB', years_of_experience=3, district='Kampala',
            )
            HospitalAffiliation.objects.create(hospital=self.mengo, professional=pro, position='Doctor',
                                               start_date=date(2024, 1, 1), status=status)
        row = next(h for h in self.client.get(BASE).json()['page']['results'] if h['name'] == 'Mengo Hospital')
        self.assertEqual((row['approved_professionals'], row['pending_affiliations']), (2, 1))
        detail = self.client.get(f'{BASE}{self.mengo.pk}/').json()
        self.assertEqual(len(detail['affiliations']), 4)
        self.assertEqual(detail['approved_professionals'], 2)

    def test_detail_and_missing_hospital(self):
        detail = self.client.get(f'{BASE}{self.gulu.pk}/').json()
        self.assertEqual((detail['name'], detail['status']['value'], detail['district']),
                         ('Gulu Clinic', 'pending', 'Gulu'))
        self.assertIn('form', detail)
        self.assertEqual(self.client.get(f'{BASE}999999/').status_code, 404)


class EditAndReviewTests(HospitalApiTestCase):
    def test_editing_changes_details_but_never_the_status(self):
        hospital = make_hospital('Mengo Hospital', ApprovalStatus.APPROVED)
        response = self.client.put(f'{BASE}{hospital.pk}/', {**HOSPITAL, 'status': 'rejected'},
                                   content_type='application/json')
        self.assertEqual(response.status_code, 200)
        hospital.refresh_from_db()
        self.assertEqual((hospital.name, hospital.district, hospital.status),
                         ('Kira Health Centre IV', 'Wakiso', ApprovalStatus.APPROVED))
        entry = LogEntry.objects.get(object_id=str(hospital.pk))
        self.assertEqual(entry.action_flag, CHANGE)
        self.assertIn('Edited hospital details', entry.change_message)

    def test_invalid_edit_saves_nothing(self):
        hospital = make_hospital()
        response = self.client.put(f'{BASE}{hospital.pk}/', {**HOSPITAL, 'email': 'bad'},
                                   content_type='application/json')
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.json()['form']['fields']['email']['errors'])
        hospital.refresh_from_db()
        self.assertEqual(hospital.name, 'Mengo Hospital')

    def test_approve_and_reject_are_logged(self):
        hospital = make_hospital()
        url = f'{BASE}{hospital.pk}/review/'
        response = self.client.post(url, {'action': 'approve'}, content_type='application/json')
        self.assertEqual(response.json()['status']['value'], 'approved')
        self.client.post(url, {'action': 'reject'}, content_type='application/json')
        hospital.refresh_from_db()
        self.assertEqual(hospital.status, ApprovalStatus.REJECTED)
        self.assertEqual(
            list(LogEntry.objects.filter(object_id=str(hospital.pk)).order_by('pk').values_list('change_message', flat=True)),
            ['Approved hospital registration.', 'Rejected hospital registration.'],
        )
        self.assertEqual(self.client.post(url, {'action': 'delete'}, content_type='application/json').status_code, 400)


class ImportApiTests(HospitalApiTestCase):
    def test_template_download(self):
        response = self.client.get(f'{BASE}import/template/')
        self.assertEqual(response['Content-Type'], 'text/csv; charset=utf-8')
        self.assertIn('attachment', response['Content-Disposition'])
        rows = list(csv.reader(io.StringIO(response.content.decode())))
        self.assertEqual(tuple(rows[0]), importer.COLUMNS)
        self.assertEqual(rows[1], [importer.EXAMPLE_ROW[c] for c in importer.COLUMNS])
        self.assertEqual(len(rows), 2)
        rules = self.client.get(f'{BASE}import/template/', {'format': 'json'}).json()
        self.assertEqual(rules['example'], importer.EXAMPLE_ROW)
        self.assertEqual([c['name'] for c in rules['columns'] if c['required']],
                         ['name', 'facility_type', 'district', 'address', 'phone_number', 'email'])

    def test_downloaded_template_imports_once_the_example_is_replaced(self):
        template = self.client.get(f'{BASE}import/template/').content.decode()
        unchanged = self.client.post(f'{BASE}import/', {'file': csv_upload('', header=template)}).json()
        self.assertEqual((unchanged['imported'], unchanged['rejected']), (0, 1))
        self.assertFalse(Hospital.objects.exists())

        header = template.splitlines()[0] + '\n'
        body = 'Gulu Community Clinic,clinic,,Gulu,Main Street,+256712345678,clinic@example.org,,,,\n'
        result = self.client.post(f'{BASE}import/', {'file': csv_upload(body, header=header)}).json()
        self.assertEqual(result['imported'], 1)
        self.assertEqual(Hospital.objects.get().status, ApprovalStatus.PENDING)

    def test_preview_saves_nothing(self):
        response = self.client.post(f'{BASE}import/preview/', {'file': csv_upload(GOOD)})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['valid'], 1)
        self.assertFalse(Hospital.objects.exists())

    def test_import_saves_pending_hospitals_with_an_audit_entry(self):
        make_hospital('Mengo Hospital')
        response = self.client.post(f'{BASE}import/', {'file': csv_upload(
            GOOD + 'Mengo Hospital,general_hospital,,Kampala,Hill,+256414000009,m@h.example,,,\n'
            + 'Bad,clinic,,Gulu,Road,12,bad,,,\n'
        )})
        data = response.json()
        self.assertEqual((data['imported'], data['skipped'], data['rejected']), (1, 1, 1))
        self.assertEqual([r['row'] for r in data['rows'] if r['status'] == 'invalid'], [4])
        hospital = Hospital.objects.get(name='Kira Health Centre')
        self.assertEqual(hospital.status, ApprovalStatus.PENDING)
        entry = LogEntry.objects.get(object_id=str(hospital.pk))
        self.assertEqual((entry.user, entry.action_flag), (self.admin, ADDITION))
        self.assertIn('Imported from CSV file "hospitals.csv"', entry.change_message)

    def test_import_returns_the_failed_rows_as_csv(self):
        import csv
        import io

        response = self.client.post(f'{BASE}import/', {'file': csv_upload(
            GOOD + 'Bad,clinic,,Gulu,Road,12,bad,,,\n'
        )})
        data = response.json()
        self.assertEqual((data['total'], data['imported'], data['rejected']), (2, 1, 1))
        rows = list(csv.DictReader(io.StringIO(data['failed_csv'])))
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['name'], rows[0]['csv_row']), ('Bad', '3'))
        self.assertIn('Email address', rows[0]['errors'])
        # Nothing failed: no file to download.
        clean = self.client.post(f'{BASE}import/', {'file': csv_upload(
            GOOD.replace('Kira Health Centre', 'Kawempe HC').replace('HC/2024/17', 'HC/2024/99'))})
        self.assertIsNone(clean.json()['failed_csv'])

    def test_unusable_files_get_a_clear_message(self):
        response = self.client.post(f'{BASE}import/', {})
        self.assertEqual((response.status_code, response.json()['detail']), (400, 'Choose a CSV file to upload.'))
        response = self.client.post(f'{BASE}import/preview/', {'file': csv_upload(GOOD, header='name\n')})
        self.assertEqual(response.status_code, 400)
        self.assertIn('missing these required columns', response.json()['detail'])
        self.assertFalse(Hospital.objects.exists())


class AffiliationIntegrationTests(HospitalApiTestCase):
    """New hospitals work with the professional affiliation workflow and eligibility."""

    def setUp(self):
        super().setUp()
        user = User.objects.create_user('grace@example.com', PASSWORD, first_name='Grace', last_name='Akello',
                                        role=User.Role.HEALTHCARE_PROFESSIONAL)
        self.pro = ProfessionalProfile.objects.create(
            user=user, professional_title='nurse', registration_number='UNMC/12345', professional_council='unmc',
            qualification='Diploma in Nursing', years_of_experience=6, district='Kampala',
        )
        ProfessionalService.objects.create(professional=self.pro,
                                           service=HomeCareService.objects.get(name='Dressing changes'))
        self.pro.verification_records.get(status=VerificationStatus.PENDING).record_decision(
            status=VerificationStatus.VERIFIED, checked_by=self.admin,
            source_reference=f'{OFFICIAL_PORTAL_URL} - searched', notes='Checked.',
        )
        self.pro_client = self.as_user(user)

    def request_affiliation(self, hospital_pk):
        return self.pro_client.post('/professional/affiliations/', {
            'hospital': hospital_pk, 'position': 'Ward Nurse', 'start_date': '2024-01-15',
        })

    def test_new_hospital_must_be_approved_before_professionals_can_request_it(self):
        hospital_id = self.client.post(BASE, HOSPITAL, content_type='application/json').json()['id']
        # Pending: not offered, and a forced request is refused.
        page = self.pro_client.get('/professional/affiliations/')
        self.assertNotIn(hospital_id, [h.pk for h in page.context['form'].fields['hospital'].queryset])
        self.request_affiliation(hospital_id)
        self.assertFalse(HospitalAffiliation.objects.exists())

        self.client.post(f'{BASE}{hospital_id}/review/', {'action': 'approve'}, content_type='application/json')
        self.request_affiliation(hospital_id)
        affiliation = HospitalAffiliation.objects.get()
        self.assertEqual(affiliation.status, ApprovalStatus.PENDING)
        self.assertFalse(check_eligibility(self.pro).affiliated)

        self.client.post(f'/administration/affiliations/{affiliation.pk}/review/', {'action': 'approve'})
        affiliation.refresh_from_db()
        self.assertEqual(affiliation.status, ApprovalStatus.APPROVED)
        self.assertTrue(check_eligibility(self.pro).eligible)

        # Rejecting the hospital later removes eligibility without touching the
        # professional's licence verification.
        self.client.post(f'{BASE}{hospital_id}/review/', {'action': 'reject'}, content_type='application/json')
        eligibility = check_eligibility(self.pro)
        self.assertFalse(eligibility.affiliated)
        self.assertTrue(eligibility.verified)

    def test_approving_a_hospital_does_not_verify_or_affiliate_anyone(self):
        user = User.objects.create_user('new@example.com', None, first_name='New', last_name='Nurse',
                                        role=User.Role.HEALTHCARE_PROFESSIONAL)
        unverified = ProfessionalProfile.objects.create(
            user=user, professional_title='nurse', registration_number='UNMC/999', professional_council='unmc',
            qualification='Diploma in Nursing', years_of_experience=2, district='Kampala',
        )  # its verification check stays Pending
        hospital = make_hospital()
        HospitalAffiliation.objects.create(hospital=hospital, professional=unverified, position='Nurse',
                                           start_date=date(2024, 1, 1))
        self.client.post(f'{BASE}{hospital.pk}/review/', {'action': 'approve'}, content_type='application/json')
        self.assertEqual(HospitalAffiliation.objects.get().status, ApprovalStatus.PENDING)
        self.assertFalse(check_eligibility(unverified).verified)

    def test_imported_hospitals_cannot_be_requested_until_approved(self):
        self.client.post(f'{BASE}import/', {'file': csv_upload(GOOD)})
        hospital = Hospital.objects.get()
        self.request_affiliation(hospital.pk)
        self.assertFalse(HospitalAffiliation.objects.exists())
