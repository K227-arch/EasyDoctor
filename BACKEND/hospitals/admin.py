from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db.models import Count, Q
from django.urls import reverse
from django.utils.html import format_html

from .models import ApprovalStatus, Hospital, HospitalAffiliation


class ReviewPermissionMixin:
    """
    Only users with the model's review permission (superusers have it
    automatically) may approve or reject records or edit their status.
    Everyone else sees the status as read-only, so new records stay Pending.
    """

    review_permission = None  # e.g. 'hospitals.review_hospital'

    def has_review_permission(self, request, obj=None):
        return request.user.has_perm(self.review_permission)

    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj))
        if not self.has_review_permission(request, obj):
            fields.append('status')
        return fields


class ReviewActionsMixin(ReviewPermissionMixin):
    actions = ('approve_selected', 'reject_selected')

    @admin.action(description='Approve selected', permissions=['review'])
    def approve_selected(self, request, queryset):
        self._review(request, queryset, 'approve', 'approved')

    @admin.action(description='Reject selected', permissions=['review'])
    def reject_selected(self, request, queryset):
        self._review(request, queryset, 'reject', 'rejected')

    def _review(self, request, queryset, method, past_tense):
        # Save one by one so every record is validated (e.g. an affiliation
        # can't be approved before its hospital).
        done, problems = 0, []
        for obj in queryset:
            try:
                getattr(obj, method)()
                done += 1
            except ValidationError as error:
                problems.append(f'{obj}: {" ".join(error.messages)}')
        if done:
            self.message_user(request, f'{done} record(s) {past_tense}.', messages.SUCCESS)
        for problem in problems:
            self.message_user(request, f'Not {past_tense}: {problem}', messages.ERROR)


class HospitalAffiliationInline(ReviewPermissionMixin, admin.TabularInline):
    model = HospitalAffiliation
    review_permission = 'hospitals.review_hospitalaffiliation'
    fields = ('professional', 'position', 'department', 'start_date', 'status', 'created_at')
    readonly_fields = ('created_at',)
    autocomplete_fields = ('professional',)
    extra = 0
    show_change_link = True


@admin.register(Hospital)
class HospitalAdmin(ReviewActionsMixin, admin.ModelAdmin):
    review_permission = 'hospitals.review_hospital'
    list_display = (
        'name', 'facility_type', 'district', 'registration_number',
        'status', 'approved_professionals', 'created_at',
    )
    list_filter = ('facility_type', 'status', 'district')
    search_fields = ('name', 'registration_number')
    readonly_fields = ('created_at', 'updated_at')
    inlines = (HospitalAffiliationInline,)

    fieldsets = (
        ('Basic information', {
            'fields': ('name', 'facility_type', 'registration_number', 'description', 'logo'),
        }),
        ('Contact information', {'fields': ('email', 'phone_number', 'website')}),
        ('Location', {'fields': ('district', 'address', 'latitude', 'longitude')}),
        ('Management', {'fields': ('status', 'created_at', 'updated_at')}),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            _approved_professionals=Count(
                'affiliations', filter=Q(affiliations__status=ApprovalStatus.APPROVED)
            )
        )

    @admin.display(description='Approved professionals', ordering='_approved_professionals')
    def approved_professionals(self, obj):
        return obj._approved_professionals


@admin.register(HospitalAffiliation)
class HospitalAffiliationAdmin(ReviewActionsMixin, admin.ModelAdmin):
    review_permission = 'hospitals.review_hospitalaffiliation'
    list_display = (
        'professional_name', 'professional_email', 'hospital', 'position',
        'department', 'status', 'hospital_status', 'start_date', 'created_at',
    )
    list_filter = ('status', 'hospital__status')
    search_fields = (
        'hospital__name',
        'professional__user__first_name',
        'professional__user__last_name',
        'professional__user__email',
    )
    list_select_related = ('hospital', 'professional__user')
    autocomplete_fields = ('hospital', 'professional')
    readonly_fields = ('professional_profile_link', 'created_at')

    fieldsets = (
        (None, {'fields': ('hospital', 'professional', 'professional_profile_link')}),
        ('Role at the facility', {'fields': ('position', 'department', 'start_date')}),
        ('Review', {'fields': ('status', 'created_at')}),
    )

    @admin.display(description='Professional', ordering='professional__user__last_name')
    def professional_name(self, obj):
        return obj.professional.user.get_full_name()

    @admin.display(description='Email', ordering='professional__user__email')
    def professional_email(self, obj):
        return obj.professional.user.email

    @admin.display(description='Hospital status', ordering='hospital__status')
    def hospital_status(self, obj):
        return obj.hospital.get_status_display()

    @admin.display(description='Professional profile')
    def professional_profile_link(self, obj):
        if not obj.pk:
            return '-'
        url = reverse('admin:professionals_professionalprofile_change', args=[obj.professional_id])
        return format_html('<a href="{}">Open professional profile</a>', url)
