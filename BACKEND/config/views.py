"""
Public pages of the EasyDoctor website.

Templates live in FRONTEND/templates (see TEMPLATES['DIRS'] in settings).
"""

from django.db.models import Prefetch
from django.shortcuts import render

from services.models import HomeCareService, ServiceCategory

from .presentation import category_icon

# How many of a category's services to show on its card when the category
# has no description of its own.
SERVICE_HIGHLIGHTS_PER_CATEGORY = 3


def home(request):
    """The landing page. Service categories come from the catalogue in the database."""
    categories = ServiceCategory.objects.active().prefetch_related(
        Prefetch(
            'services',
            queryset=HomeCareService.objects.filter(is_active=True).order_by('id'),
            to_attr='active_services',
        )
    )
    service_categories = [
        {
            'name': category.name,
            'description': category.description,
            'highlights': [
                service.name
                for service in category.active_services[:SERVICE_HIGHLIGHTS_PER_CATEGORY]
            ],
            'icon': category_icon(category.name),
        }
        for category in categories
    ]
    return render(request, 'pages/home.html', {'service_categories': service_categories})
