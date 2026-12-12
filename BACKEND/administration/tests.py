"""
Tests for the administrator dashboard. All data is created in the temporary
test database through the same models and services the site uses.
"""

from datetime import time, timedelta

from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from appointments.models import Appointment, AppointmentStatus, CancelledBy
from appointments.services import (
    administrator_cancel_appointment,
    cancel_appointment,
    reject_appointment,
    request_appointment,
)
from availability.models import AvailabilitySlot, kampala_now
from hospitals.models import ApprovalStatus, Hospital, HospitalAffiliation
from hospitals.testing import TEST_HOSPITAL_NAME, approve_affiliation
from notifications.models import Notification, NotificationType
from patients.models import PatientProfile
from professionals.models import ProfessionalProfile
from services.models import HomeCareService, ProfessionalService, ServiceCategory
from verification.models import OFFICIAL_PORTAL_URL, ProfessionalVerification, VerificationStatus
from verification.services import is_professional_verified

from . import stats

PASSWORD = 'Sunrise-Clinic-2026!'
_counter = iter(range(1000, 100000))

PAGE_URLS = [
    ('administration:dashboard', []),
    ('administration:users', []),
    ('administration:verifications', []),
    ('administration:hospitals', []),
    ('administration:affiliations', []),
    ('administration:services', []),
    ('administration:appointments', []),
    ('administration:notifications', []),
    ('administration:reports', []),
]


def tomorrow():
    return kampala_now().date() + timedelta(days=1)


class AdminDashboardTestCase(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            email='admin@example.com', password=PASSWORD, first_name='Ada', last_name='Admin',
        )
        self.client.force_login(self.admin)

    # -- helpers -------------------------------------------------------------

    def make_patient(self, first_name='Amina', last_name='Nakato'):
        n = next(_counter)
        user = User.objects.create_user(
            f'patient{n}@example.com', PASSWORD, first_name=first_name, last_name=last_name,
            role=User.Role.PATIENT, phone_number='+256712345678',
        )
        PatientProfile.objects.create(user=user, district='Kampala', address='Plot 4, Kira Road')
        return user

    def make_professional(self, last_name='Akello', *, verify=True, slots=2, affiliated=True,
                          affiliation_hospital=None):
        """
        affiliated: give them an approved affiliation (needed to be bookable),
        with affiliation_hospital if given, else the shared test hospital.
        """
        n = next(_counter)
        user = User.objects.create_user(
            f'{last_name.lower()}{n}@example.com', PASSWORD, first_name='Grace', last_name=last_name,
            role=User.Role.HEALTHCARE_PROFESSIONAL, phone_number='+256700000001',
        )
        profile = ProfessionalProfile.objects.create(
            user=user, professional_title=ProfessionalProfile.ProfessionalTitle.NURSE,
            registration_number=f'REG/{n}', professional_council=ProfessionalProfile.ProfessionalCouncil.UNMC,
            qualification='Diploma in Nursing', years_of_experience=6, district='Kampala',
            practice_type=ProfessionalProfile.PracticeType.INDEPENDENT,
        )
        ProfessionalService.objects.create(professional=profile, service=self.service())
        if affiliated:
            approve_affiliation(profile, hospital=affiliation_hospital)
        if verify:
            self.pending_record(profile).record_decision(
                status=VerificationStatus.VERIFIED, checked_by=self.admin,
                source_reference=f'{OFFICIAL_PORTAL_URL} - searched', notes='Checked.',
            )
        for i in range(slots):
            AvailabilitySlot.objects.create(
                professional=profile, date=tomorrow() + timedelta(days=i),
                start_time=time(9), end_time=time(11),
            )
        return profile

    def service(self, name='Dressing changes'):
        return HomeCareService.objects.get(name=name)

    def pending_record(self, profile):
        return profile.verification_records.get(status=VerificationStatus.PENDING)

    def book(self, patient, professional, index=0):
        slot = professional.availability_slots.order_by('date', 'start_time')[index]
        return request_appointment(patient, professional=professional, slot=slot, service=self.service())

    def make_hospital(self, name='Mulago Clinic', status=ApprovalStatus.PENDING):
        return Hospital.objects.create(
            name=name, facility_type=Hospital.FacilityType.CLINIC, email='clinic@example.com',
            phone_number='+256414123456', district='Kampala', address='Upper Mulago Hill', status=status,
        )

    def make_staff(self, *perms, role=User.Role.ADMINISTRATOR, is_staff=True):
        n = next(_counter)
        user = User.objects.create_user(
            f'staff{n}@example.com', PASSWORD, first_name='Sam', last_name='Staff', role=role, is_staff=is_staff,
        )
        for perm in perms:
            app_label, codename = perm.split('.')
            user.user_permissions.add(Permission.objects.get(content_type__app_label=app_label, codename=codename))
        return user

    def logged(self, obj):
        return LogEntry.objects.filter(object_id=str(obj.pk), user=self.admin)


# -- Access ---------------------------------------------------------------------------


class AccessTests(AdminDashboardTestCase):
    def post_urls(self):
        patient = self.make_patient()
        pro = self.make_professional()
        appointment = self.book(patient, pro)
        hospital = self.make_hospital()
        affiliation = HospitalAffiliation.objects.create(
            hospital=hospital, professional=pro, position='Nurse', start_date=kampala_now().date(),
        )
        category = ServiceCategory.objects.first()
        return [
            (reverse('administration:user-set-active', args=[patient.pk]), {'active': '0'}),
            (reverse('administration:verification-detail', args=[pro.verification_records.first().pk]),
             {'status': 'under_review'}),
            (reverse('administration:verification-new-check', args=[pro.pk]), {}),
            (reverse('administration:hospital-review', args=[hospital.pk]), {'action': 'approve'}),
            (reverse('administration:affiliation-review', args=[affiliation.pk]), {'action': 'reject'}),
            (reverse('administration:category-set-active', args=[category.pk]), {'active': '0'}),
            (reverse('administration:service-set-active', args=[self.service().pk]), {'active': '0'}),
            (reverse('administration:appointment-cancel', args=[appointment.pk]), {'reason': 'Test'}),
        ]

    def test_administrator_can_open_every_page(self):
        for name, args in PAGE_URLS:
            with self.subTest(page=name):
                self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200)

    def test_visitors_are_sent_to_login(self):
        self.client.logout()
        for name, args in PAGE_URLS:
            with self.subTest(page=name):
                url = reverse(name, args=args)
                self.assertRedirects(self.client.get(url), f"{reverse('accounts:login')}?next={url}")

    def test_patients_professionals_and_other_staff_are_forbidden(self):
        posts = self.post_urls()
        outsiders = {
            'patient': self.make_patient(),
            'professional': self.make_professional('Outsider').user,
            'administrator role without staff access': self.make_staff(is_staff=False),
            'staff without the administrator role': self.make_staff(role=User.Role.PATIENT),
        }
        for label, user in outsiders.items():
            self.client.force_login(user)
            for name, args in PAGE_URLS:
                with self.subTest(user=label, page=name):
                    self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 403)
            for url, data in posts:
                with self.subTest(user=label, post=url):
                    self.assertEqual(self.client.post(url, data).status_code, 403)
        # Nothing was changed by any of those requests.
        self.assertFalse(Appointment.objects.filter(status=AppointmentStatus.CANCELLED).exists())
        # (The shared test hospital is approved by the fixture, to make professionals bookable.)
        self.assertFalse(
            Hospital.objects.filter(status=ApprovalStatus.APPROVED).exclude(name=TEST_HOSPITAL_NAME).exists()
        )
        self.assertTrue(ServiceCategory.objects.filter(is_active=False).count() == 0)

    def test_sections_need_their_view_permission(self):
        self.client.force_login(self.make_staff())
        self.assertEqual(self.client.get(reverse('administration:dashboard')).status_code, 200)
        self.assertEqual(self.client.get(reverse('administration:users')).status_code, 403)
        self.client.force_login(self.make_staff('accounts.view_user'))
        self.assertEqual(self.client.get(reverse('administration:users')).status_code, 200)

    def test_viewing_permission_does_not_allow_actions(self):
        posts = self.post_urls()
        viewer = self.make_staff(
            'accounts.view_user', 'verification.view_professionalverification', 'hospitals.view_hospital',
            'hospitals.view_hospitalaffiliation', 'services.view_servicecategory',
            'appointments.view_appointment',
        )
        self.client.force_login(viewer)
        for url, data in posts:
            with self.subTest(post=url):
                self.assertEqual(self.client.post(url, data).status_code, 403)

    def test_actions_need_post(self):
        hospital = self.make_hospital()
        response = self.client.get(reverse('administration:hospital-review', args=[hospital.pk]))
        self.assertEqual(response.status_code, 405)

    def test_administrator_is_sent_to_the_dashboard_after_login(self):
        self.assertRedirects(self.client.get(reverse('accounts:dashboard')), reverse('administration:dashboard'))

    def test_pages_are_not_cached(self):
        response = self.client.get(reverse('administration:users'))
        self.assertIn('no-cache', response['Cache-Control'])


# -- Overview and reports -----------------------------------------------------------------


class StatisticsTests(AdminDashboardTestCase):
    def setUp(self):
        super().setUp()
        self.patients = [self.make_patient(), self.make_patient('Bosco')]
        # Hospitals first: the verified professional is affiliated with the
        # approved one (needed to be bookable), so no other hospital is added.
        approved = self.make_hospital('Approved Hospital', ApprovalStatus.APPROVED)
        self.make_hospital('Pending One')
        self.make_hospital('Pending Two')
        self.verified = self.make_professional('Verified', affiliation_hospital=approved)
        self.awaiting = [self.make_professional('Waiting', verify=False, affiliated=False),
                         self.make_professional('Reviewing', verify=False, affiliated=False)]
        self.pending_record(self.awaiting[1]).record_decision(
            status=VerificationStatus.UNDER_REVIEW, checked_by=self.admin)
        self.pending = self.book(self.patients[0], self.verified, 0)
        self.rejected = self.book(self.patients[1], self.verified, 1)
        reject_appointment(self.verified.user, self.rejected)

    def test_overview_figures_come_from_the_database(self):
        figures = self.client.get(reverse('administration:dashboard')).context['stats']
        self.assertEqual(figures['patients'], 2)
        self.assertEqual(figures['professionals'], 3)
        self.assertEqual(figures['verified_professionals'], 1)
        self.assertEqual(figures['awaiting_verification'], 2)
        self.assertEqual(figures['approved_hospitals'], 1)
        self.assertEqual(figures['pending_hospitals'], 2)
        self.assertEqual(figures['appointments'], 2)
        self.assertEqual(figures['pending_appointments'], 1)
        self.assertEqual(figures['completed_appointments'], 0)

    def test_overview_lists_work_waiting_for_review(self):
        response = self.client.get(reverse('administration:dashboard'))
        self.assertEqual(len(response.context['awaiting']), 2)
        self.assertContains(response, 'Pending One')

    def test_reports_count_statuses_and_services(self):
        report = self.client.get(reverse('administration:reports')).context['report']
        statuses = {row['key']: row['value'] for row in report['appointment_statuses']}
        self.assertEqual(statuses, {'pending': 1, 'accepted': 0, 'rejected': 1, 'cancelled': 0, 'completed': 0})
        self.assertEqual(report['top_services'][0]['label'], 'Dressing changes')
        self.assertEqual(report['top_services'][0]['value'], 2)
        self.assertEqual(report['patients']['total'], 2)
        self.assertEqual(report['professionals']['total'], 3)
        self.assertEqual(report['patients']['by_month'][-1]['value'], 2)  # this month
        self.assertEqual(sum(row['value'] for row in report['appointments_by_month']), 2)
        professionals = {row['label']: row['value'] for row in report['verification']['professionals']}
        self.assertEqual(professionals['Currently verified'], 1)
        self.assertEqual(professionals['Awaiting verification'], 2)
        hospitals = {row['key']: row['value'] for row in report['hospitals']}
        self.assertEqual(hospitals, {'pending': 2, 'approved': 1, 'rejected': 0})

    def test_bar_shares_are_relative_to_the_largest_value(self):
        rows = stats.with_shares([{'value': 4}, {'value': 1}, {'value': 0}])
        self.assertEqual([row['pct'] for row in rows], [100, 25, 0])
        self.assertEqual(stats.with_shares([{'value': 0}])[0]['pct'], 0)

    def test_last_months_cross_the_year_boundary(self):
        months = stats.last_months(3, today=timezone.datetime(2026, 2, 10).date())
        self.assertEqual([m.isoformat() for m in months], ['2025-12-01', '2026-01-01', '2026-02-01'])

    def test_no_financial_or_rating_reports(self):
        response = self.client.get(reverse('administration:reports'))
        # Only the report itself: the sidebar links to the (separate) Payments section.
        content = response.content.decode().split('class="app-content"', 1)[1]
        for word in ('Revenue', 'Payment', 'Rating', 'Review score'):
            self.assertNotIn(word, content)


# -- Users ------------------------------------------------------------------------------


class UserManagementTests(AdminDashboardTestCase):
    def test_search_and_filter(self):
        self.make_patient('Zaituni', 'Kato')
        self.make_patient('Moses', 'Okello')
        self.make_professional('Akello')
        response = self.client.get(reverse('administration:users'), {'q': 'zaituni'})
        self.assertEqual([u.first_name for u in response.context['page_obj']], ['Zaituni'])
        response = self.client.get(reverse('administration:users'), {'role': 'healthcare_professional'})
        self.assertEqual([u.last_name for u in response.context['page_obj']], ['Akello'])
        response = self.client.get(reverse('administration:users'), {'q': 'moses okello', 'role': 'patient'})
        self.assertEqual(len(response.context['page_obj']), 1)

    def test_invalid_filter_values_are_ignored(self):
        self.make_patient()
        response = self.client.get(reverse('administration:users'), {'role': 'wizard'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context['page_obj']), 2)  # patient + admin

    def test_detail_shows_profile_but_never_the_password(self):
        patient = self.make_patient()
        response = self.client.get(reverse('administration:user-detail', args=[patient.pk]))
        self.assertContains(response, 'Patient profile')
        self.assertContains(response, 'Kampala')
        self.assertNotContains(response, patient.password)
        self.assertNotContains(response, 'pbkdf2')

    def test_professional_detail_shows_verification(self):
        pro = self.make_professional()
        response = self.client.get(reverse('administration:user-detail', args=[pro.user.pk]))
        self.assertContains(response, pro.registration_number)
        self.assertContains(response, 'Verified')

    def test_deactivate_and_reactivate_keeps_history(self):
        patient = self.make_patient()
        pro = self.make_professional()
        appointment = self.book(patient, pro)
        url = reverse('administration:user-set-active', args=[patient.pk])
        self.client.post(url, {'active': '0'})
        patient.refresh_from_db()
        self.assertFalse(patient.is_active)
        self.assertTrue(Appointment.objects.filter(pk=appointment.pk).exists())
        self.assertTrue(self.logged(patient).filter(change_message='Deactivated account.').exists())
        self.client.post(url, {'active': '1'})
        patient.refresh_from_db()
        self.assertTrue(patient.is_active)

    def test_administrator_cannot_deactivate_themselves(self):
        response = self.client.post(reverse('administration:user-set-active', args=[self.admin.pk]), {'active': '0'})
        self.assertEqual(response.status_code, 403)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)

    def test_only_superusers_can_change_superusers(self):
        staff = self.make_staff('accounts.view_user', 'accounts.change_user')
        self.client.force_login(staff)
        response = self.client.post(reverse('administration:user-set-active', args=[self.admin.pk]), {'active': '0'})
        self.assertEqual(response.status_code, 403)
        patient = self.make_patient()
        self.client.post(reverse('administration:user-set-active', args=[patient.pk]), {'active': '0'})
        patient.refresh_from_db()
        self.assertFalse(patient.is_active)


# -- Verification ---------------------------------------------------------------------


class VerificationTests(AdminDashboardTestCase):
    def setUp(self):
        super().setUp()
        self.pro = self.make_professional(verify=False)
        self.record = self.pending_record(self.pro)
        self.url = reverse('administration:verification-detail', args=[self.record.pk])

    def decide(self, **data):
        return self.client.post(self.url, data)

    def test_queue_lists_professionals_awaiting_verification(self):
        response = self.client.get(reverse('administration:verifications'))
        self.assertEqual(list(response.context['page_obj']), [self.record])
        self.assertContains(response, OFFICIAL_PORTAL_URL)

    def test_detail_shows_registration_and_profile_for_the_manual_check(self):
        response = self.client.get(self.url)
        self.assertContains(response, self.pro.registration_number)
        self.assertContains(response, 'Uganda Nurses and Midwives Council')
        self.assertContains(response, 'Diploma in Nursing')
        self.assertContains(response, OFFICIAL_PORTAL_URL)

    def test_verify_records_the_administrator_and_licence_expiry(self):
        expiry = kampala_now().date() + timedelta(days=365)
        response = self.decide(status='verified', source_reference=f'{OFFICIAL_PORTAL_URL} - found',
                               notes='Licence active.', licence_expiry_date=expiry.isoformat())
        self.assertRedirects(response, self.url)
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, VerificationStatus.VERIFIED)
        self.assertEqual(self.record.checked_by, self.admin)
        self.assertEqual(self.record.licence_expiry_date, expiry)
        self.assertEqual(self.record.verification_notes, 'Licence active.')
        self.assertTrue(is_professional_verified(self.pro))
        self.assertTrue(self.logged(self.record).exists())

    def test_rejection_needs_notes_and_source(self):
        response = self.decide(status='rejected')
        self.assertEqual(response.status_code, 200)
        form = response.context['form']
        self.assertIn('notes', form.errors)
        self.assertIn('source_reference', form.errors)
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, VerificationStatus.PENDING)

    def test_reject_with_notes(self):
        self.decide(status='rejected', source_reference=OFFICIAL_PORTAL_URL, notes='Number not found.')
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, VerificationStatus.REJECTED)
        self.assertFalse(is_professional_verified(self.pro))

    def test_expired_licence_cannot_be_verified(self):
        response = self.decide(status='verified', source_reference=OFFICIAL_PORTAL_URL,
                               licence_expiry_date=(kampala_now().date() - timedelta(days=1)).isoformat())
        self.assertIn('licence_expiry_date', response.context['form'].errors)
        self.assertFalse(is_professional_verified(self.pro))

    def test_decided_records_are_history_and_cannot_be_changed(self):
        self.decide(status='rejected', source_reference=OFFICIAL_PORTAL_URL, notes='Not found.')
        self.decide(status='verified', source_reference=OFFICIAL_PORTAL_URL)
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, VerificationStatus.REJECTED)
        self.assertIsNone(self.client.get(self.url).context['form'])

    def test_new_check_after_rejection_and_history(self):
        self.decide(status='rejected', source_reference=OFFICIAL_PORTAL_URL, notes='Not found.')
        response = self.client.post(reverse('administration:verification-new-check', args=[self.pro.pk]))
        new = self.pending_record(self.pro)
        self.assertRedirects(response, reverse('administration:verification-detail', args=[new.pk]))
        history = self.client.get(reverse('administration:verification-detail', args=[new.pk])).context['other_records']
        self.assertEqual(list(history), [self.record])
        self.assertEqual(ProfessionalVerification.objects.filter(professional=self.pro).count(), 2)

    def test_no_new_check_while_one_is_open(self):
        self.client.post(reverse('administration:verification-new-check', args=[self.pro.pk]))
        self.assertEqual(ProfessionalVerification.objects.filter(professional=self.pro).count(), 1)

    def test_reviewing_needs_the_review_permission(self):
        viewer = self.make_staff('verification.view_professionalverification')
        self.client.force_login(viewer)
        self.assertIsNone(self.client.get(self.url).context['form'])
        self.assertEqual(self.decide(status='under_review').status_code, 403)

    def test_tabs_and_search(self):
        other = self.make_professional('Verified')
        response = self.client.get(reverse('administration:verifications'), {'tab': 'verified'})
        self.assertEqual([r.professional for r in response.context['page_obj']], [other])
        response = self.client.get(reverse('administration:verifications'),
                                   {'tab': 'all', 'q': self.pro.registration_number})
        self.assertEqual(list(response.context['page_obj']), [self.record])


# -- Hospitals and affiliations ------------------------------------------------------------


class HospitalTests(AdminDashboardTestCase):
    def setUp(self):
        super().setUp()
        self.hospital = self.make_hospital()
        self.pro = self.make_professional(affiliated=False)  # these tests look at affiliations directly
        self.affiliation = HospitalAffiliation.objects.create(
            hospital=self.hospital, professional=self.pro, position='Ward Nurse', start_date=kampala_now().date(),
        )

    def review_hospital(self, action):
        return self.client.post(reverse('administration:hospital-review', args=[self.hospital.pk]), {'action': action})

    def review_affiliation(self, action):
        return self.client.post(reverse('administration:affiliation-review', args=[self.affiliation.pk]),
                                {'action': action}, follow=True)

    def test_search_and_filter(self):
        self.make_hospital('Nsambya Hospital', ApprovalStatus.APPROVED)
        response = self.client.get(reverse('administration:hospitals'), {'q': 'nsambya'})
        self.assertEqual([h.name for h in response.context['page_obj']], ['Nsambya Hospital'])
        response = self.client.get(reverse('administration:hospitals'), {'status': 'pending'})
        self.assertEqual(list(response.context['page_obj']), [self.hospital])

    def test_detail_lists_associated_professionals(self):
        response = self.client.get(reverse('administration:hospital-detail', args=[self.hospital.pk]))
        self.assertContains(response, self.pro.user.get_full_name())
        self.assertContains(response, 'Ward Nurse')

    def test_approve_and_reject_hospital(self):
        self.review_hospital('approve')
        self.hospital.refresh_from_db()
        self.assertEqual(self.hospital.status, ApprovalStatus.APPROVED)
        self.assertTrue(self.logged(self.hospital).exists())
        self.review_hospital('reject')
        self.hospital.refresh_from_db()
        self.assertEqual(self.hospital.status, ApprovalStatus.REJECTED)

    def test_hospital_approval_does_not_verify_professionals(self):
        unverified = self.make_professional('Unverified', verify=False, affiliated=False)
        HospitalAffiliation.objects.create(hospital=self.hospital, professional=unverified,
                                           position='Nurse', start_date=kampala_now().date())
        self.review_hospital('approve')
        self.assertFalse(is_professional_verified(unverified))

    def test_affiliation_needs_an_approved_hospital(self):
        response = self.review_affiliation('approve')
        self.assertContains(response, 'only be approved once its hospital is approved')
        self.affiliation.refresh_from_db()
        self.assertEqual(self.affiliation.status, ApprovalStatus.PENDING)

        self.review_hospital('approve')
        self.review_affiliation('approve')
        self.affiliation.refresh_from_db()
        self.assertEqual(self.affiliation.status, ApprovalStatus.APPROVED)

    def test_reject_affiliation(self):
        self.review_affiliation('reject')
        self.affiliation.refresh_from_db()
        self.assertEqual(self.affiliation.status, ApprovalStatus.REJECTED)

    def test_affiliation_tabs(self):
        response = self.client.get(reverse('administration:affiliations'))
        self.assertEqual(list(response.context['page_obj']), [self.affiliation])
        response = self.client.get(reverse('administration:affiliations'), {'tab': 'approved'})
        self.assertEqual(list(response.context['page_obj']), [])

    def test_unknown_action_changes_nothing(self):
        self.review_hospital('delete')
        self.hospital.refresh_from_db()
        self.assertEqual(self.hospital.status, ApprovalStatus.PENDING)
        self.assertTrue(Hospital.objects.filter(pk=self.hospital.pk).exists())


# -- Services ----------------------------------------------------------------------------


class ServiceManagementTests(AdminDashboardTestCase):
    def test_shows_the_predefined_catalogue(self):
        response = self.client.get(reverse('administration:services'))
        self.assertEqual(len(response.context['categories']), 9)
        self.assertContains(response, 'Wound Care and Dressing')
        self.assertContains(response, 'Dressing changes')

    def test_deactivate_and_activate_category(self):
        category = ServiceCategory.objects.get(name='Injections')
        url = reverse('administration:category-set-active', args=[category.pk])
        self.client.post(url, {'active': '0'})
        category.refresh_from_db()
        self.assertFalse(category.is_active)
        self.assertFalse(HomeCareService.objects.selectable().filter(category=category).exists())
        self.client.post(url, {'active': '1'})
        category.refresh_from_db()
        self.assertTrue(category.is_active)

    def test_deactivate_service_keeps_it_in_the_catalogue(self):
        service = self.service()
        self.client.post(reverse('administration:service-set-active', args=[service.pk]), {'active': '0'})
        service.refresh_from_db()
        self.assertFalse(service.is_active)
        self.assertTrue(self.logged(service).exists())
        self.assertEqual(ServiceCategory.objects.count(), 9)

    def test_no_way_to_add_categories_or_services(self):
        before = (ServiceCategory.objects.count(), HomeCareService.objects.count())
        response = self.client.post(reverse('administration:services'), {'name': 'New category'})
        self.assertEqual(response.status_code, 405)
        self.assertEqual((ServiceCategory.objects.count(), HomeCareService.objects.count()), before)


# -- Appointments ----------------------------------------------------------------------


class AppointmentManagementTests(AdminDashboardTestCase):
    def setUp(self):
        super().setUp()
        self.patient = self.make_patient('Amina', 'Nakato')
        self.other_patient = self.make_patient('Brian', 'Ssali')
        self.pro = self.make_professional('Akello', slots=3)
        self.appointment = self.book(self.patient, self.pro, 0)
        self.other = self.book(self.other_patient, self.pro, 1)
        self.cancel_url = reverse('administration:appointment-cancel', args=[self.appointment.pk])
        self.detail_url = reverse('administration:appointment-detail', args=[self.appointment.pk])

    def listed(self, **params):
        response = self.client.get(reverse('administration:appointments'), params)
        return list(response.context['page_obj'])

    def test_filters(self):
        reject_appointment(self.pro.user, self.other)
        self.assertEqual(self.listed(status='rejected'), [self.other])
        self.assertEqual(self.listed(patient='amina'), [self.appointment])
        self.assertEqual(len(self.listed(professional='akello')), 2)
        self.assertEqual(self.listed(date_from=self.other.date.isoformat()), [self.other])
        self.assertEqual(self.listed(date_to=self.appointment.date.isoformat()), [self.appointment])
        self.assertEqual(self.listed(q=f'#{self.other.pk}'), [self.other])
        self.assertEqual(len(self.listed(q='dressing')), 2)
        self.assertEqual(len(self.listed(date_from='not-a-date')), 2)

    def test_detail(self):
        response = self.client.get(self.detail_url)
        self.assertContains(response, 'Dressing changes')
        self.assertContains(response, 'Amina Nakato')
        self.assertIsNotNone(response.context['cancel_form'])

    def test_administrator_cancellation_uses_the_cancellation_workflow(self):
        response = self.client.post(self.cancel_url, {'reason': 'Professional unavailable.'})
        self.assertRedirects(response, self.detail_url)
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.status, AppointmentStatus.CANCELLED)
        self.assertEqual(self.appointment.cancelled_by, CancelledBy.ADMINISTRATOR)
        self.assertEqual(self.appointment.cancellation_reason, 'Professional unavailable.')
        self.assertIsNotNone(self.appointment.cancelled_at)
        notified = Notification.objects.filter(
            appointment=self.appointment, notification_type=NotificationType.CANCELLED_BY_ADMINISTRATOR,
        )
        self.assertEqual({n.recipient for n in notified}, {self.patient, self.pro.user})
        # The administrator who cancelled is recorded and shown.
        response = self.client.get(self.detail_url)
        self.assertEqual(response.context['cancelled_by_admin_user'], self.admin)
        self.assertContains(response, 'Professional unavailable.')
        self.assertContains(response, self.admin.email)
        self.assertIsNone(response.context['cancel_form'])

    def test_cancellation_needs_a_reason(self):
        self.client.post(self.cancel_url, {'reason': '   '})
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.status, AppointmentStatus.PENDING)

    def test_closed_appointments_cannot_be_cancelled_or_reopened(self):
        reject_appointment(self.pro.user, self.appointment)
        response = self.client.post(self.cancel_url, {'reason': 'Trying anyway.'}, follow=True)
        self.assertContains(response, 'was not cancelled')
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.status, AppointmentStatus.REJECTED)
        self.assertEqual(self.appointment.cancellation_reason, '')
        self.assertIsNone(self.client.get(self.detail_url).context['cancel_form'])

    def test_patient_cancellation_history_is_shown(self):
        cancel_appointment(self.patient, self.appointment, reason='Feeling better.')
        response = self.client.get(self.detail_url)
        self.assertContains(response, 'Feeling better.')
        self.assertContains(response, 'Amina Nakato')
        self.assertIsNone(response.context['cancelled_by_admin_user'])
        self.assertEqual(self.listed(status='cancelled'), [self.appointment])

    def test_service_refuses_non_administrators(self):
        from django.core.exceptions import PermissionDenied
        for user in (self.patient, self.pro.user, self.make_staff()):
            with self.subTest(user=user), self.assertRaises(PermissionDenied):
                administrator_cancel_appointment(user, self.appointment, 'No.')
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.status, AppointmentStatus.PENDING)


# -- Notifications ---------------------------------------------------------------------


class NotificationOverviewTests(AdminDashboardTestCase):
    def setUp(self):
        super().setUp()
        self.patient = self.make_patient('Amina', 'Nakato')
        self.pro = self.make_professional('Akello')
        self.book(self.patient, self.pro)  # notifies both

    def listed(self, **params):
        return list(self.client.get(reverse('administration:notifications'), params).context['page_obj'])

    def test_filters(self):
        self.assertEqual(len(self.listed()), 2)
        self.assertEqual([n.recipient for n in self.listed(recipient='amina')], [self.patient])
        self.assertEqual([n.recipient for n in self.listed(notification_type='new_appointment_request')],
                         [self.pro.user])
        Notification.objects.filter(recipient=self.patient).update(is_read=True, read_at=timezone.now())
        self.assertEqual([n.recipient for n in self.listed(read='read')], [self.patient])
        self.assertEqual([n.recipient for n in self.listed(read='unread')], [self.pro.user])
        today = timezone.localdate().isoformat()
        self.assertEqual(len(self.listed(date_from=today, date_to=today)), 2)
        self.assertEqual(self.listed(date_to=(timezone.localdate() - timedelta(days=1)).isoformat()), [])

    def test_viewing_does_not_mark_notifications_read(self):
        self.client.get(reverse('administration:notifications'))
        self.assertFalse(Notification.objects.filter(is_read=True).exists())

    def test_overview_is_read_only(self):
        response = self.client.post(reverse('administration:notifications'))
        self.assertEqual(response.status_code, 405)
        self.assertEqual(Notification.objects.count(), 2)
        self.assertFalse(Notification.objects.filter(is_read=True).exists())
