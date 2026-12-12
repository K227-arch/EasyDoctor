from django.contrib import admin
from django.db.models import Exists, OuterRef
from django.urls import reverse
from django.utils.html import format_html

from professionals.eligibility import eligible_professionals
from verification.services import current_verifications

from .models import AvailabilitySlot


class PeriodFilter(admin.SimpleListFilter):
    title = 'period'
    parameter_name = 'period'

    def lookups(self, request, model_admin):
        return (('upcoming', 'Upcoming'), ('past', 'Past'))

    def queryset(self, request, queryset):
        if self.value() == 'upcoming':
            return queryset.upcoming()
        if self.value() == 'past':
            return queryset.past()
        return queryset


class VerifiedFilter(admin.SimpleListFilter):
    title = 'professional currently verified'
    parameter_name = 'verified'

    def lookups(self, request, model_admin):
        return (('yes', 'Yes'), ('no', 'No'))

    def queryset(self, request, queryset):
        verified = current_verifications().values('professional')
        if self.value() == 'yes':
            return queryset.filter(professional__in=verified)
        if self.value() == 'no':
            return queryset.exclude(professional__in=verified)
        return queryset


@admin.register(AvailabilitySlot)
class AvailabilitySlotAdmin(admin.ModelAdmin):
    list_display = (
        'date', 'start_time', 'end_time', 'professional_name', 'professional_email',
        'is_available', 'professional_verified', 'shown_to_patients', 'updated_at',
    )
    list_filter = ('date', 'is_available', PeriodFilter, VerifiedFilter)
    search_fields = (
        'professional__user__first_name', 'professional__user__last_name',
        'professional__user__email',
    )
    date_hierarchy = 'date'
    list_select_related = ('professional__user',)
    autocomplete_fields = ('professional',)
    readonly_fields = ('professional_profile_link', 'created_at', 'updated_at')
    fieldsets = (
        (None, {'fields': ('professional', 'professional_profile_link')}),
        ('Time (Africa/Kampala)', {'fields': ('date', 'start_time', 'end_time', 'is_available')}),
        ('Record dates', {'fields': ('created_at', 'updated_at')}),
    )

    def get_queryset(self, request):
        # Subqueries instead of a verification and eligibility lookup per row.
        return super().get_queryset(request).annotate(
            _verified=Exists(current_verifications().filter(professional=OuterRef('professional'))),
            _eligible=Exists(eligible_professionals().filter(pk=OuterRef('professional'))),
        )

    @admin.display(description='Professional', ordering='professional__user__last_name')
    def professional_name(self, obj):
        return obj.professional.user.get_full_name()

    @admin.display(description='Email', ordering='professional__user__email')
    def professional_email(self, obj):
        return obj.professional.user.email

    @admin.display(description='Verified', boolean=True, ordering='_verified')
    def professional_verified(self, obj):
        return obj._verified

    @admin.display(description='Shown to patients', boolean=True)
    def shown_to_patients(self, obj):
        return obj.is_available and not obj.has_ended and obj._eligible

    @admin.display(description='Professional profile')
    def professional_profile_link(self, obj):
        if not obj.pk:
            return '-'
        url = reverse('admin:professionals_professionalprofile_change', args=[obj.professional_id])
        return format_html('<a href="{}">Open professional profile: {}</a>', url, obj.professional.user)
