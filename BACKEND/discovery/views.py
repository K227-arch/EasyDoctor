"""
Read-only JSON endpoints for patients to discover professionals.

Only GET is accepted, so nothing here can change a profile. There is no
frontend yet; these return JSON for it (or a mobile app) to use later.
"""

from functools import wraps

from django.core.paginator import Paginator
from django.http import JsonResponse
from django.views.decorators.http import require_GET

from .forms import ProfessionalSearchForm
from .search import get_discoverable_professional, search_professionals, with_discovery_details
from .serializers import professional_result


def can_use_discovery(user):
    """Signed-in, active patients; staff too, for support and checking results."""
    return bool(
        user.is_authenticated and user.is_active and (user.is_patient or user.is_staff)
    )


def discovery_access(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({'detail': 'Sign in to search for professionals.'}, status=401)
        if not can_use_discovery(request.user):
            return JsonResponse({'detail': 'Professional search is available to patients.'}, status=403)
        return view(request, *args, **kwargs)
    return wrapper


@require_GET
@discovery_access
def professional_search(request):
    form = ProfessionalSearchForm(request.GET)
    if not form.is_valid():
        return JsonResponse({'detail': 'Invalid search filters.', 'errors': form.errors}, status=400)

    filters = form.search_filters()
    professionals = with_discovery_details(
        search_professionals(**filters), filters['available_date'],
    )
    paginator = Paginator(professionals, form.cleaned_data['page_size'])
    number = form.cleaned_data['page']
    if number > paginator.num_pages:  # num_pages is 1 even with no results
        return JsonResponse({'detail': 'This page does not exist.'}, status=404)
    page = paginator.page(number)

    return JsonResponse({
        'count': paginator.count,
        'page': page.number,
        'page_size': paginator.per_page,
        'num_pages': paginator.num_pages,
        'next_page': page.next_page_number() if page.has_next() else None,
        'previous_page': page.previous_page_number() if page.has_previous() else None,
        'filters': {
            'service': filters['service'].pk if filters['service'] else None,
            'district': filters['district'] or None,
            'professional_title': filters['professional_title'] or None,
            'practice_type': filters['practice_type'] or None,
            'available': bool(filters['available'] or filters['available_date']),
            'available_date': filters['available_date'].isoformat() if filters['available_date'] else None,
        },
        'results': [professional_result(p, request) for p in page.object_list],
        'message': None if paginator.count else 'No verified professionals match these filters.',
    })


@require_GET
@discovery_access
def professional_detail(request, pk):
    profile = get_discoverable_professional(pk)
    if profile is None:
        return JsonResponse({'detail': 'Professional not found.'}, status=404)
    return JsonResponse(professional_result(profile, request))
