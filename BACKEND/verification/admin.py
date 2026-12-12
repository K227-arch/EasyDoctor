from django import forms
from django.contrib import admin, messages
from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join

from .models import (
    DECISION_STATUSES,
    FINAL_STATUSES,
    OFFICIAL_PORTAL_URL,
    REVIEW_PERMISSION,
    ProfessionalVerification,
    VerificationStatus,
)

DECISION_FIELDS = (
    'status', 'verification_method', 'source_reference',
    'verification_notes', 'licence_expiry_date',
)


class VerificationAdminForm(forms.ModelForm):
    """Stamps who recorded a decision and when, from the logged-in admin."""

    request_user = None  # set by the admin for each request

    class Meta:
        model = ProfessionalVerification
        fields = '__all__'

    def clean(self):
        cleaned = super().clean()
        status = cleaned.get('status', self.instance.status)
        decision_changed = any(f in self.changed_data for f in DECISION_FIELDS)
        if status in DECISION_STATUSES and (decision_changed or not self.instance.pk):
            self.instance.checked_by = self.request_user
            self.instance.checked_at = timezone.now()
        return cleaned

    def _update_errors(self, errors):
        # Model rules may name fields that are read-only on this page (e.g.
        # checked_by); show those messages at the top instead of crashing.
        if hasattr(errors, 'error_dict'):
            remapped = {}
            for field, field_errors in errors.error_dict.items():
                key = field if field in self.fields else NON_FIELD_ERRORS
                remapped.setdefault(key, []).extend(field_errors)
            errors = ValidationError(remapped)
        super()._update_errors(errors)


@admin.register(ProfessionalVerification)
class ProfessionalVerificationAdmin(admin.ModelAdmin):
    form = VerificationAdminForm
    list_display = (
        'professional_name', 'professional_email', 'registration_number',
        'professional_council', 'status', 'currently_verified', 'licence_expiry_date',
        'checked_by', 'checked_at', 'created_at',
    )
    list_filter = ('professional_council', 'status', 'verification_method')
    search_fields = (
        'professional__user__first_name', 'professional__user__last_name',
        'professional__user__email', 'registration_number',
    )
    list_select_related = ('professional__user', 'checked_by')
    autocomplete_fields = ('professional',)
    date_hierarchy = 'created_at'
    actions = ('mark_under_review', 'mark_expired')

    fieldsets = (
        ('Professional', {
            'fields': ('professional', 'professional_profile_link',
                       'registration_number', 'professional_council'),
        }),
        ('Check on the official portal', {
            'description': format_html(
                'Search the registration number manually on the official '
                '<a href="{0}" target="_blank" rel="noopener">Uganda eHealth Professionals Portal</a> '
                '({0}), then record exactly what you found. EasyDoctor has no automatic link to the portal.',
                OFFICIAL_PORTAL_URL,
            ),
            'fields': DECISION_FIELDS,
        }),
        ('Who checked and when', {
            'fields': ('checked_by', 'checked_at', 'currently_verified', 'created_at', 'updated_at'),
        }),
        ('Verification history for this professional', {
            'fields': ('verification_history',),
        }),
    )

    # -- Permissions --------------------------------------------------

    def has_review_permission(self, request, obj=None):
        return request.user.has_perm(REVIEW_PERMISSION)

    def has_delete_permission(self, request, obj=None):
        return False  # history is never deleted

    def get_readonly_fields(self, request, obj=None):
        fields = ['professional_profile_link', 'checked_by', 'checked_at',
                  'currently_verified', 'created_at', 'updated_at', 'verification_history']
        if obj is not None:
            fields += ['professional', 'registration_number', 'professional_council']
        # Lock decided records based on the *saved* status: after a failed
        # submit, `obj` holds the unsaved values typed into the form.
        saved_status = (
            ProfessionalVerification.objects.filter(pk=obj.pk).values_list('status', flat=True).first()
            if obj is not None else None
        )
        if saved_status in FINAL_STATUSES:
            fields += list(DECISION_FIELDS)  # decided records are locked
        elif not self.has_review_permission(request, obj):
            fields += list(DECISION_FIELDS)
        return fields

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        return type(form.__name__, (form,), {'request_user': request.user})

    # -- Actions ------------------------------------------------------

    @admin.action(description='Mark selected as Under Review', permissions=['review'])
    def mark_under_review(self, request, queryset):
        self._run(request, queryset, 'Marked under review',
                  lambda record: record.record_decision(
                      status=VerificationStatus.UNDER_REVIEW, checked_by=request.user))

    @admin.action(description='Mark selected Verified records as Expired', permissions=['review'])
    def mark_expired(self, request, queryset):
        self._run(request, queryset, 'Marked expired', lambda record: record.mark_expired())

    def _run(self, request, queryset, label, operation):
        done, problems = 0, []
        for record in queryset:
            try:
                operation(record)
                done += 1
            except ValidationError as error:
                problems.append(f'{record}: {" ".join(error.messages)}')
        if done:
            self.message_user(request, f'{label}: {done} record(s).', messages.SUCCESS)
        for problem in problems:
            self.message_user(request, f'Not changed - {problem}', messages.ERROR)

    # -- Display helpers ----------------------------------------------

    @admin.display(description='Professional', ordering='professional__user__last_name')
    def professional_name(self, obj):
        return obj.professional.user.get_full_name() if obj.professional else '(profile deleted)'

    @admin.display(description='Email', ordering='professional__user__email')
    def professional_email(self, obj):
        return obj.professional.user.email if obj.professional else '-'

    @admin.display(description='Currently verified', boolean=True)
    def currently_verified(self, obj):
        return obj.is_current

    @admin.display(description='Professional profile')
    def professional_profile_link(self, obj):
        if not obj or not obj.professional_id:
            return '-'
        url = reverse('admin:professionals_professionalprofile_change', args=[obj.professional_id])
        return format_html('<a href="{}">Open professional profile</a>', url)

    @admin.display(description='Previous and other records')
    def verification_history(self, obj):
        if not obj or not obj.professional_id:
            return '-'
        records = (
            ProfessionalVerification.objects
            .filter(professional_id=obj.professional_id)
            .exclude(pk=obj.pk)
            .select_related('checked_by')
            .order_by('-created_at')
        )
        if not records:
            return 'No other verification records.'
        rows = format_html_join(
            '', '<tr><td><a href="{}">{}</a></td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>',
            (
                (
                    reverse('admin:verification_professionalverification_change', args=[r.pk]),
                    r.created_at.strftime('%Y-%m-%d'),
                    r.registration_number,
                    r.get_professional_council_display(),
                    r.get_status_display(),
                    r.checked_by or '-',
                    r.checked_at.strftime('%Y-%m-%d %H:%M') if r.checked_at else '-',
                )
                for r in records
            ),
        )
        return format_html(
            '<table><tr><th>Created</th><th>Registration no.</th><th>Council</th>'
            '<th>Status</th><th>Checked by</th><th>Checked at</th></tr>{}</table>',
            rows,
        )
