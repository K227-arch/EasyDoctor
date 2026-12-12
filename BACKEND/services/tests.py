from io import StringIO

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.urls import reverse

from professionals.models import ProfessionalProfile

from .catalogue import HOME_CARE_CATALOGUE, seed_catalogue
from .models import HomeCareService, ProfessionalService, ServiceCategory
from .selection import selectable_services, selected_service_ids, set_professional_services

User = get_user_model()

# These users and profiles exist only in the temporary test database.


def make_professional(email, reg_no):
    user = User.objects.create_user(
        email, 'S3cure-pass!', first_name='Test', last_name='Pro',
        role=User.Role.HEALTHCARE_PROFESSIONAL,
    )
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


def service(name):
    return HomeCareService.objects.get(name=name)


class CatalogueSeedTests(TestCase):
    """The data migration has already run in the test database."""

    def test_exactly_the_nine_categories_in_order(self):
        names = list(ServiceCategory.objects.values_list('name', flat=True))
        self.assertEqual(names, [name for name, _ in HOME_CARE_CATALOGUE])
        self.assertEqual(len(names), 9)

    def test_exactly_the_listed_services_per_category(self):
        for category_name, service_names in HOME_CARE_CATALOGUE:
            category = ServiceCategory.objects.get(name=category_name)
            self.assertEqual(
                sorted(category.services.values_list('name', flat=True)), sorted(service_names),
            )
        self.assertEqual(HomeCareService.objects.count(), 34)
        self.assertTrue(HomeCareService.objects.filter(is_active=True).count() == 34)

    def test_seeding_again_creates_no_duplicates(self):
        self.assertEqual(seed_catalogue(ServiceCategory, HomeCareService), (0, 0))
        out = StringIO()
        call_command('seed_home_care_services', stdout=out)
        call_command('seed_home_care_services', stdout=out)
        self.assertEqual(ServiceCategory.objects.count(), 9)
        self.assertEqual(HomeCareService.objects.count(), 34)
        self.assertIn('0 categories and 0 service(s) created', out.getvalue())

    def test_seed_restores_missing_items_and_keeps_admin_changes(self):
        injections = ServiceCategory.objects.get(name='Injections')
        injections.is_active = False
        injections.save()
        service('Breastfeeding support').delete()

        self.assertEqual(seed_catalogue(ServiceCategory, HomeCareService), (0, 1))
        injections.refresh_from_db()
        self.assertFalse(injections.is_active)  # not reactivated
        self.assertEqual(HomeCareService.objects.count(), 34)

    def test_seed_assigns_no_services_to_professionals(self):
        make_professional('nurse@example.com', 'RN/1001')
        call_command('seed_home_care_services', stdout=StringIO())
        self.assertFalse(ProfessionalService.objects.exists())


class CategoryAndServiceModelTests(TestCase):
    def test_create_category_and_service(self):
        category = ServiceCategory.objects.create(name='  Test   Category ', description=' Optional ')
        self.assertEqual(category.name, 'Test Category')
        self.assertEqual(category.description, 'Optional')
        self.assertTrue(category.is_active)
        item = HomeCareService.objects.create(category=category, name='Test service')
        self.assertEqual(list(category.services.all()), [item])
        self.assertTrue(item.is_selectable)
        self.assertIsNotNone(item.created_at)
        self.assertIsNotNone(item.updated_at)

    def test_category_names_unique_ignoring_case(self):
        with self.assertRaises(ValidationError):
            ServiceCategory.objects.create(name='paediatric care')

    def test_service_names_unique_within_category(self):
        category = ServiceCategory.objects.get(name='Injections')
        with self.assertRaises(ValidationError):
            HomeCareService.objects.create(category=category, name='PRESCRIBED intramuscular injections')
        # The database constraint holds even without model validation.
        with self.assertRaises(IntegrityError), transaction.atomic():
            HomeCareService.objects.bulk_create(
                [HomeCareService(category=category, name='prescribed intramuscular injections')]
            )

    def test_same_service_name_allowed_in_another_category(self):
        other = ServiceCategory.objects.get(name='Paediatric Care')
        HomeCareService.objects.create(category=other, name='Wound cleaning')
        self.assertEqual(HomeCareService.objects.filter(name='Wound cleaning').count(), 2)

    def test_selectable_needs_active_service_and_category(self):
        total = selectable_services().count()
        item = service('Wound cleaning')
        item.is_active = False
        item.save()
        self.assertEqual(selectable_services().count(), total - 1)

        category = ServiceCategory.objects.get(name='Injections')
        category.is_active = False
        category.save()
        self.assertEqual(selectable_services().count(), total - 1 - 3)
        self.assertFalse(service('Prescribed subcutaneous injections').is_selectable)

    def test_category_with_services_cannot_be_deleted(self):
        with self.assertRaises(ProtectedError):
            ServiceCategory.objects.get(name='Injections').delete()


class ProfessionalServiceTests(TestCase):
    def setUp(self):
        self.nurse = make_professional('nurse@example.com', 'RN/1001')
        self.midwife = make_professional('midwife@example.com', 'RM/2002')
        self.dressing = service('Dressing changes')
        self.newborn = service('Newborn wellbeing checks')

    def test_new_professional_offers_nothing(self):
        self.assertFalse(self.nurse.service_assignments.exists())

    def test_many_to_many_in_both_directions(self):
        for pro in (self.nurse, self.midwife):
            ProfessionalService.objects.create(professional=pro, service=self.newborn)
        ProfessionalService.objects.create(professional=self.nurse, service=self.dressing)

        self.assertEqual(
            set(HomeCareService.objects.offered_by(self.nurse)), {self.newborn, self.dressing},
        )
        self.assertEqual(
            {a.professional for a in self.newborn.professional_assignments.all()},
            {self.nurse, self.midwife},
        )

    def test_duplicate_assignment_rejected(self):
        ProfessionalService.objects.create(professional=self.nurse, service=self.dressing)
        with self.assertRaisesMessage(ValidationError, 'already offers this service'):
            ProfessionalService.objects.create(professional=self.nurse, service=self.dressing)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProfessionalService.objects.bulk_create(
                [ProfessionalService(professional=self.nurse, service=self.dressing)]
            )
        self.assertEqual(self.nurse.service_assignments.count(), 1)

    def test_inactive_service_cannot_be_selected(self):
        self.dressing.is_active = False
        self.dressing.save()
        with self.assertRaisesMessage(ValidationError, 'not active'):
            ProfessionalService.objects.create(professional=self.nurse, service=self.dressing)

    def test_service_in_inactive_category_cannot_be_selected(self):
        category = self.newborn.category
        category.is_active = False
        category.save()
        with self.assertRaises(ValidationError):
            ProfessionalService.objects.create(professional=self.nurse, service=self.newborn)

    def test_existing_assignment_survives_deactivation(self):
        assignment = ProfessionalService.objects.create(professional=self.nurse, service=self.dressing)
        self.dressing.is_active = False
        self.dressing.save()
        assignment.save()  # still valid
        self.assertTrue(ProfessionalService.objects.filter(pk=assignment.pk).exists())
        self.assertFalse(ProfessionalService.objects.active().filter(pk=assignment.pk).exists())

    def test_service_in_use_cannot_be_deleted(self):
        ProfessionalService.objects.create(professional=self.nurse, service=self.dressing)
        with self.assertRaises(ProtectedError):
            self.dressing.delete()

    def test_deleting_profile_removes_its_assignments(self):
        ProfessionalService.objects.create(professional=self.nurse, service=self.dressing)
        self.nurse.delete()
        self.assertFalse(ProfessionalService.objects.exists())
        self.assertTrue(HomeCareService.objects.filter(pk=self.dressing.pk).exists())


class SelectionTests(TestCase):
    def setUp(self):
        self.pro = make_professional('nurse@example.com', 'RN/1001')
        self.a = service('Wound cleaning')
        self.b = service('Dressing changes')
        self.c = service('Diabetes monitoring')

    def test_select_and_deselect(self):
        self.assertEqual(set_professional_services(self.pro, [self.a, self.b]), (2, 0))
        self.assertEqual(selected_service_ids(self.pro), {self.a.pk, self.b.pk})

        self.assertEqual(set_professional_services(self.pro, [self.b.pk, self.c.pk]), (1, 1))
        self.assertEqual(selected_service_ids(self.pro), {self.b.pk, self.c.pk})

        self.assertEqual(set_professional_services(self.pro, []), (0, 2))
        self.assertFalse(self.pro.service_assignments.exists())

    def test_same_selection_twice_changes_nothing(self):
        set_professional_services(self.pro, [self.a, self.a])
        self.assertEqual(set_professional_services(self.pro, [self.a]), (0, 0))
        self.assertEqual(self.pro.service_assignments.count(), 1)

    def test_inactive_service_rejected_and_nothing_changes(self):
        set_professional_services(self.pro, [self.a])
        self.c.is_active = False
        self.c.save()
        with self.assertRaisesMessage(ValidationError, 'Diabetes monitoring'):
            set_professional_services(self.pro, [self.b, self.c])
        self.assertEqual(selected_service_ids(self.pro), {self.a.pk})

    def test_unknown_service_id_rejected(self):
        with self.assertRaises(ValidationError):
            set_professional_services(self.pro, [999999])

    def test_deactivated_assignment_left_alone(self):
        set_professional_services(self.pro, [self.a, self.b])
        self.a.is_active = False
        self.a.save()
        set_professional_services(self.pro, [self.c])
        self.assertEqual(
            set(self.pro.service_assignments.values_list('service_id', flat=True)),
            {self.a.pk, self.c.pk},
        )


class ServicesAdminTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            'admin@example.com', 'S3cure-pass!', first_name='Ad', last_name='Min',
            role=User.Role.ADMINISTRATOR,
        )
        self.client.force_login(self.admin)
        self.pro = make_professional('nurse@example.com', 'RN/1001')
        self.dressing = service('Dressing changes')
        ProfessionalService.objects.create(professional=self.pro, service=self.dressing)

    def test_pages_load(self):
        category = self.dressing.category
        assignment = ProfessionalService.objects.get()
        urls = [
            reverse('admin:services_servicecategory_changelist'),
            reverse('admin:services_servicecategory_change', args=[category.pk]),
            reverse('admin:services_homecareservice_changelist'),
            reverse('admin:services_homecareservice_change', args=[self.dressing.pk]),
            reverse('admin:services_professionalservice_changelist'),
            reverse('admin:services_professionalservice_change', args=[assignment.pk]),
            reverse('admin:services_professionalservice_add'),
            reverse('admin:professionals_professionalprofile_change', args=[self.pro.pk]),
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_service_page_lists_its_professionals(self):
        url = reverse('admin:services_homecareservice_change', args=[self.dressing.pk])
        self.assertContains(self.client.get(url), 'nurse@example.com')

    def test_profile_page_lists_offered_services(self):
        url = reverse('admin:professionals_professionalprofile_change', args=[self.pro.pk])
        response = self.client.get(url)
        self.assertContains(response, 'Home care services offered')
        self.assertContains(response, 'Dressing changes')

    def test_deactivate_and_activate_actions(self):
        url = reverse('admin:services_homecareservice_changelist')
        self.client.post(url, {'action': 'deactivate_selected', '_selected_action': [self.dressing.pk]})
        self.dressing.refresh_from_db()
        self.assertFalse(self.dressing.is_active)
        self.client.post(url, {'action': 'activate_selected', '_selected_action': [self.dressing.pk]})
        self.dressing.refresh_from_db()
        self.assertTrue(self.dressing.is_active)

    def test_service_autocomplete_offers_only_selectable_services(self):
        wound = service('Wound cleaning')
        wound.is_active = False
        wound.save()
        response = self.client.get(reverse('admin:autocomplete'), {
            'term': 'wound', 'app_label': 'services',
            'model_name': 'professionalservice', 'field_name': 'service',
        })
        names = [r['text'] for r in response.json()['results']]
        self.assertIn('Wound progress monitoring', names)
        self.assertNotIn('Wound cleaning', names)

    def test_admin_cannot_assign_inactive_service(self):
        wound = service('Wound cleaning')
        wound.is_active = False
        wound.save()
        response = self.client.post(
            reverse('admin:services_professionalservice_add'),
            {'professional': self.pro.pk, 'service': wound.pk},
        )
        self.assertEqual(response.status_code, 200)  # form redisplayed with an error
        self.assertContains(response, 'not active in the catalogue')
        self.assertEqual(ProfessionalService.objects.count(), 1)

    def test_admin_cannot_add_duplicate_assignment(self):
        response = self.client.post(
            reverse('admin:services_professionalservice_add'),
            {'professional': self.pro.pk, 'service': self.dressing.pk},
        )
        self.assertContains(response, 'already offers this service')
        self.assertEqual(ProfessionalService.objects.count(), 1)
