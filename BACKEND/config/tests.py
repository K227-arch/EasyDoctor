from django.contrib.staticfiles import finders
from django.test import TestCase
from django.urls import reverse

from config.context_processors import frontend_links
from services.models import ServiceCategory


class LandingPageTests(TestCase):
    """The catalogue categories are seeded by a data migration, so they exist here."""

    def get_home(self):
        return self.client.get(reverse('home'))

    def test_home_page_loads_with_shared_layout(self):
        response = self.get_home()
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'pages/home.html')
        self.assertTemplateUsed(response, 'base.html')
        self.assertTemplateUsed(response, 'partials/_navbar.html')
        self.assertTemplateUsed(response, 'partials/_footer.html')
        self.assertContains(response, 'Find Trusted Care.')

    def test_home_page_links_project_static_files(self):
        response = self.get_home()
        for path in ('css/easydoctor.css', 'js/main.js', 'images/hero-home-visit.jpg', 'images/logo-mark.svg'):
            self.assertContains(response, f'/static/{path}')
            self.assertIsNotNone(finders.find(path), f'{path} is not found by the static finders')

    def test_service_cards_come_from_active_categories(self):
        response = self.get_home()
        names = [card['name'] for card in response.context['service_categories']]
        self.assertEqual(names, list(ServiceCategory.objects.active().values_list('name', flat=True)))
        self.assertContains(response, 'Wound Care and Dressing')

    def test_inactive_category_is_not_shown(self):
        category = ServiceCategory.objects.get(name='Injections')
        category.is_active = False
        category.save()
        response = self.get_home()
        names = [card['name'] for card in response.context['service_categories']]
        self.assertNotIn('Injections', names)

    def test_category_description_is_used_when_set(self):
        category = ServiceCategory.objects.get(name='Postpartum Care')
        category.description = 'Support for mothers and newborns after birth.'
        category.save()
        self.assertContains(self.get_home(), 'Support for mothers and newborns after birth.')

    def test_empty_catalogue_shows_message(self):
        ServiceCategory.objects.update(is_active=False)
        self.assertContains(self.get_home(), 'will be listed here soon')

    def test_missing_auth_pages_render_as_placeholders(self):
        links = frontend_links(None)['frontend_links']
        response = self.get_home()
        if links['login'] is None:
            self.assertContains(response, 'data-coming-soon="Signing in"')
        if links['register'] is None:
            self.assertContains(response, 'data-coming-soon="Creating an account"')


class AdminThemeTests(TestCase):
    def test_admin_pages_load_the_easydoctor_colour_theme(self):
        response = self.client.get(reverse('admin:login'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '/static/css/admin-theme.css')
        self.assertContains(response, '/static/admin/css/base.css')  # Django's own styles still load
        self.assertIsNotNone(finders.find('css/admin-theme.css'))
