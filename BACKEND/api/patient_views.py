"""
Patient endpoints for the React app.

Each one reuses the code behind the matching patient page, so the business
rules (who can be found, filters, name search, page size) are not repeated.
"""

from django.utils import dateformat
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from patients.views import professional_search_results

from .forms_schema import form_schema
from .permissions import role_required

PatientOnly = role_required(User.Role.PATIENT)


def _initials(user):
    return f'{user.first_name[:1]}{user.last_name[:1]}'.upper()


def professional_card(profile):
    """What a search result card shows (the same fields as the old card, no contact details)."""
    user = profile.user
    slot = profile.discovery_slots[0] if profile.discovery_slots else None
    return {
        'id': profile.pk,
        'full_name': user.get_full_name(),
        'initials': _initials(user),
        'profile_picture_url': profile.profile_picture.url if profile.profile_picture else None,
        'professional_title': profile.get_professional_title_display(),
        'qualification': profile.qualification,
        'years_of_experience': profile.years_of_experience,
        'district': profile.district,
        'practice_type': profile.get_practice_type_display(),
        'affiliations': [a.hospital.name for a in profile.discovery_affiliations],
        # Formatted as the template does: date:"D j M" and time:"H:i".
        'next_slot': {
            'date': dateformat.format(slot.date, 'D j M'),
            'start_time': dateformat.time_format(slot.start_time, 'H:i'),
        } if slot else None,
    }


def page_data(page):
    if page is None:
        return None
    return {
        'count': page.paginator.count,
        'number': page.number,
        'num_pages': page.paginator.num_pages,
        'previous_page_number': page.previous_page_number() if page.has_previous() else None,
        'next_page_number': page.next_page_number() if page.has_next() else None,
        'results': [professional_card(p) for p in page.object_list],
    }


@method_decorator(never_cache, name='dispatch')
class ProfessionalSearchView(APIView):
    """
    GET with the same query string as /patient/professionals/ (q, service,
    district, professional_title, practice_type, available, available_date,
    page). `page` is null when a filter is invalid; the form then carries
    the errors, as on the old page.
    """

    permission_classes = [PatientOnly]

    def get(self, request):
        result = professional_search_results(request.GET)
        return Response({
            'form': form_schema(result['form']),
            'page': page_data(result['page']),
            'filters_applied': result['filters_applied'],
            'active_filter_count': result['active_filter_count'],
            'filters_open': result['filters_open'],
        })
