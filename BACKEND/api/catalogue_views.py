"""
The public service catalogue for the React app: the home page's Services
section and the patient Find Healthcare page. Both list the same active
categories and services as the old pages (config.views.home and
patients.views.find_healthcare); the catalogue is public, as on the home page.
"""

from django.db.models import Prefetch
from django.utils.decorators import method_decorator
from django.utils.text import Truncator
from django.views.decorators.cache import never_cache
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from config.presentation import category_icon
from services.models import HomeCareService, ServiceCategory


def catalogue():
    return ServiceCategory.objects.active().prefetch_related(
        Prefetch('services', queryset=HomeCareService.objects.filter(is_active=True).order_by('id'),
                 to_attr='active_services'),
    )


@method_decorator(never_cache, name='dispatch')
class ServiceCategoriesView(APIView):
    """GET: the active categories, in catalogue order, each with its active services."""

    permission_classes = [AllowAny]

    def get(self, request):
        return Response({'categories': [
            {
                'id': category.pk,
                'name': category.name,
                # As the templates' truncatewords:22.
                'description': Truncator(category.description).words(22) if category.description else '',
                'icon': category_icon(category.name),
                'services': [{'id': s.pk, 'name': s.name} for s in category.active_services],
            }
            for category in catalogue()
        ]})
