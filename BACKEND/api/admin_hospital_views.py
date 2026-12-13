"""
Hospital management endpoints for the React administrator dashboard.

Access follows the administrator dashboard (administration.access): an
administrator (Administrator role + staff) with hospitals.view_hospital may
look; adding and importing need hospitals.add_hospital, editing needs
hospitals.change_hospital, and approving or rejecting needs
hospitals.review_hospital. Every change is written to the admin log
(administration.audit), as on the Django pages.

New and imported hospitals are always Pending. CSV parsing, validation and
duplicate detection happen here (hospitals.importer); React only uploads the
file and shows the result.
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from administration import audit
from administration.access import ACTION_PERMISSIONS, VIEW_PERMISSIONS, is_administrator
from administration.forms import HospitalFilterForm, HospitalForm
from hospitals import importer
from hospitals.models import ApprovalStatus, Hospital
from verification.services import is_professional_verified

from .forms_schema import form_schema

HOSPITALS_PER_PAGE = 20
_REVIEW_ACTIONS = {'approve': 'Approved', 'reject': 'Rejected'}


class HospitalSection(BasePermission):
    """An administrator who may open the hospitals section."""

    message = 'You do not have access to hospital management.'

    def has_permission(self, request, view):
        user = request.user
        return is_administrator(user) and user.has_perm(VIEW_PERMISSIONS['hospitals'])


def _require(user, action):
    if not user.has_perm(ACTION_PERMISSIONS[action]):
        raise PermissionDenied


def _can(user):
    return {
        action: user.has_perm(ACTION_PERMISSIONS[action])
        for action in ('add_hospital', 'change_hospital', 'review_hospital', 'review_affiliation')
    }


def _choice(value, label):
    return {'value': value, 'label': str(label)}


def _with_counts(queryset):
    return queryset.annotate(
        approved_professionals=Count('affiliations', filter=Q(affiliations__status=ApprovalStatus.APPROVED)),
        pending_affiliations=Count('affiliations', filter=Q(affiliations__status=ApprovalStatus.PENDING)),
    )


def hospital_row(hospital):
    return {
        'id': hospital.pk,
        'name': hospital.name,
        'facility_type': _choice(hospital.facility_type, hospital.get_facility_type_display()),
        'district': hospital.district,
        'registration_number': hospital.registration_number,
        'status': _choice(hospital.status, hospital.get_status_display()),
        'approved_professionals': hospital.approved_professionals,
        'pending_affiliations': hospital.pending_affiliations,
        'created_at': hospital.created_at.isoformat(),
    }


def _history(hospital):
    return [
        {
            'message': entry.get_change_message() or entry.get_action_flag_display(),
            'user': entry.user.get_full_name() or entry.user.email,
            'time': entry.action_time.isoformat(),
        }
        for entry in audit.history(hospital)[:20]
    ]


def hospital_detail(hospital, user, form=None):
    affiliations = hospital.affiliations.select_related('professional__user').order_by(
        'status', 'professional__user__last_name',
    )
    return {
        **hospital_row(hospital),
        'address': hospital.address,
        'phone_number': hospital.phone_number,
        'email': hospital.email,
        'website': hospital.website,
        'latitude': None if hospital.latitude is None else str(hospital.latitude),
        'longitude': None if hospital.longitude is None else str(hospital.longitude),
        'description': hospital.description,
        'updated_at': hospital.updated_at.isoformat(),
        'affiliations': [
            {
                'id': a.pk,
                'professional': a.professional.user.get_full_name(),
                'professional_title': a.professional.get_professional_title_display(),
                'position': a.position,
                'department': a.department,
                'start_date': a.start_date.isoformat(),
                'status': _choice(a.status, a.get_status_display()),
                'professional_verified': is_professional_verified(a.professional),
            }
            for a in affiliations
        ],
        'history': _history(hospital),
        'form': form_schema(form or HospitalForm(instance=hospital)),
        'can': _can(user),
    }


@method_decorator(never_cache, name='dispatch')
class HospitalListView(APIView):
    """GET: search and filter (q, district, facility_type, status, page). POST: add a hospital."""

    permission_classes = [HospitalSection]

    def get(self, request):
        filters = HospitalFilterForm(request.GET)
        queryset = _with_counts(Hospital.objects.all())
        if q := filters.value('q'):
            queryset = queryset.filter(
                Q(name__icontains=q) | Q(registration_number__icontains=q) | Q(district__icontains=q)
            )
        if district := filters.value('district'):
            queryset = queryset.filter(district__iexact=' '.join(district.split()))
        if facility_type := filters.value('facility_type'):
            queryset = queryset.filter(facility_type=facility_type)
        if status := filters.value('status'):
            queryset = queryset.filter(status=status)
        paginator = Paginator(queryset.order_by('name', 'pk'), HOSPITALS_PER_PAGE)
        page = paginator.get_page(request.GET.get('page'))
        counts = {row['status']: row['n'] for row in Hospital.objects.values('status').annotate(n=Count('pk'))}
        return Response({
            'filters': form_schema(filters if filters.is_bound else HospitalFilterForm()),
            'status_counts': [
                {**_choice(value, label), 'count': counts.get(value, 0)}
                for value, label in ApprovalStatus.choices
            ],
            'districts': list(
                Hospital.objects.order_by('district').values_list('district', flat=True).distinct()
            ),
            'page': {
                'count': paginator.count,
                'number': page.number,
                'num_pages': paginator.num_pages,
                'results': [hospital_row(h) for h in page.object_list],
            },
            'can': _can(request.user),
        })

    def post(self, request):
        _require(request.user, 'add_hospital')
        form = HospitalForm(data=request.data)
        if not form.is_valid():
            return Response({'form': form_schema(form)}, status=400)
        try:
            with transaction.atomic():
                hospital = form.save()  # always Pending
                audit.record_addition(request.user, hospital, 'Added hospital (Pending review).')
        except ValidationError as error:
            form.add_error(None, error)
            return Response({'form': form_schema(form)}, status=400)
        return Response({'id': hospital.pk, 'status': hospital.status}, status=201)


@method_decorator(never_cache, name='dispatch')
class HospitalFormView(APIView):
    """The empty add-hospital form, described for React."""

    permission_classes = [HospitalSection]

    def get(self, request):
        _require(request.user, 'add_hospital')
        return Response({'form': form_schema(HospitalForm())})


@method_decorator(never_cache, name='dispatch')
class HospitalDetailView(APIView):
    """GET: details, affiliations and history. PUT/PATCH: edit the details (never the status)."""

    permission_classes = [HospitalSection]

    def get(self, request, pk):
        hospital = get_object_or_404(_with_counts(Hospital.objects.all()), pk=pk)
        return Response(hospital_detail(hospital, request.user))

    def put(self, request, pk):
        _require(request.user, 'change_hospital')
        hospital = get_object_or_404(Hospital, pk=pk)
        form = HospitalForm(data=request.data, instance=hospital)
        if form.is_valid():
            try:
                with transaction.atomic():
                    form.save()
                    if form.changed_data:
                        audit.record(request.user, hospital,
                                     'Edited hospital details: ' + ', '.join(form.changed_data) + '.')
            except ValidationError as error:
                form.add_error(None, error)
            else:
                hospital = _with_counts(Hospital.objects.all()).get(pk=pk)
                return Response(hospital_detail(hospital, request.user))
        hospital = _with_counts(Hospital.objects.all()).get(pk=pk)
        return Response(hospital_detail(hospital, request.user, form), status=400)

    patch = put


@method_decorator(never_cache, name='dispatch')
class HospitalReviewView(APIView):
    """POST {action: approve|reject}: the same decision as the Django page, logged."""

    permission_classes = [HospitalSection]

    def post(self, request, pk):
        _require(request.user, 'review_hospital')
        hospital = get_object_or_404(Hospital, pk=pk)
        action = request.data.get('action')
        if action not in _REVIEW_ACTIONS:
            return Response({'detail': 'Choose approve or reject.'}, status=400)
        try:
            with transaction.atomic():
                getattr(hospital, action)()  # Hospital.approve() / reject()
                audit.record(request.user, hospital, f'{_REVIEW_ACTIONS[action]} hospital registration.')
        except ValidationError as error:
            return Response({'detail': ' '.join(error.messages)}, status=400)
        hospital = _with_counts(Hospital.objects.all()).get(pk=pk)
        return Response(hospital_detail(hospital, request.user))


def _uploaded_file(request):
    uploaded = request.FILES.get('file')
    if uploaded is None:
        raise importer.CSVFileError('Choose a CSV file to upload.')
    return uploaded


@method_decorator(never_cache, name='dispatch')
class HospitalImportPreviewView(APIView):
    """POST a CSV file (multipart, field "file"): what would be imported. Saves nothing."""

    permission_classes = [HospitalSection]

    def post(self, request):
        _require(request.user, 'add_hospital')
        try:
            return Response(importer.analyse_csv(_uploaded_file(request)))
        except importer.CSVFileError as error:
            return Response({'detail': str(error)}, status=400)


@method_decorator(never_cache, name='dispatch')
class HospitalImportView(APIView):
    """
    POST the same CSV file again to import it. The file is checked again on
    the server (the preview is not trusted); valid rows become Pending
    hospitals, duplicates are skipped and invalid rows rejected.
    """

    permission_classes = [HospitalSection]

    def post(self, request):
        _require(request.user, 'add_hospital')
        try:
            uploaded = _uploaded_file(request)
            file_name = uploaded.name

            def log(hospital):
                audit.record_addition(
                    request.user, hospital, f'Imported from CSV file "{file_name}" (Pending review).',
                )

            return Response(importer.import_csv(uploaded, on_created=log))
        except importer.CSVFileError as error:
            return Response({'detail': str(error)}, status=400)


@method_decorator(never_cache, name='dispatch')
class HospitalImportTemplateView(APIView):
    """GET: the CSV template (header and one example row) and, as JSON, the column rules."""

    permission_classes = [HospitalSection]

    def get(self, request):
        _require(request.user, 'add_hospital')
        if request.GET.get('format') == 'json':
            return Response({
                'columns': [
                    {'name': c, 'label': importer.COLUMN_LABELS[c], 'required': c in importer.REQUIRED_COLUMNS}
                    for c in importer.COLUMNS
                ],
                'facility_types': importer.facility_type_choices(),
                'example': importer.EXAMPLE_ROW,
                'max_rows': importer.MAX_ROWS,
                'max_file_mb': importer.MAX_FILE_BYTES // (1024 * 1024),
            })
        response = HttpResponse(importer.template_csv(), content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="easydoctor-hospitals-template.csv"'
        return response

