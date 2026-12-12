"""
Template context shared by every page.
"""

from django.conf import settings
from django.urls import NoReverseMatch, reverse

# Links the site navigation needs, by the URL name expected once the page
# exists. Until a route with that name is added, its link is None and the
# templates show a "coming soon" placeholder instead of a broken link. When
# the accounts pages are built, give their URL patterns these names (or
# change the names here) and the navigation links start working.
FRONTEND_ROUTES = {
    'login': 'accounts:login',
    'register': 'accounts:register',
    'professional_register': 'accounts:register-professional',
}


def frontend_links(request):
    links = {}
    for key, url_name in FRONTEND_ROUTES.items():
        try:
            links[key] = reverse(url_name)
        except NoReverseMatch:
            links[key] = None
    return {
        'frontend_links': links,
        # Shown on payment pages; empty values are hidden.
        'support': {'phone': settings.SUPPORT_PHONE, 'email': settings.SUPPORT_EMAIL},
    }
