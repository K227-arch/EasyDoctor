from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from services.admin import ProfessionalServiceInline

from .models import ProfessionalProfile


@admin.register(ProfessionalProfile)
class ProfessionalProfileAdmin(admin.ModelAdmin):
    list_display = (
        'professional_email', 'professional_name', 'professional_title',
        'registration_number', 'professional_council',
        'district', 'created_at',
    )
    list_filter = ('professional_title', 'professional_council')
    search_fields = (
        'user__email', 'user__first_name', 'user__last_name', 'registration_number',
    )
    list_select_related = ('user',)
    autocomplete_fields = ('user',)  # only Healthcare Professional users are offered
    # practice_type is legacy: shown read-only so old values stay visible, never
    # edited. Hospital affiliation comes only from approved affiliation records.
    readonly_fields = ('user_account_link', 'practice_type', 'created_at', 'updated_at')
    inlines = (ProfessionalServiceInline,)

    fieldsets = (
        ('Linked user', {'fields': ('user', 'user_account_link')}),
        ('Professional information', {
            'fields': (
                'professional_title', 'professional_council', 'registration_number',
                'qualification', 'years_of_experience', 'bio', 'profile_picture',
            ),
        }),
        ('Location', {'fields': ('district', 'address')}),
        ('Legacy', {'fields': ('practice_type',), 'classes': ('collapse',)}),
        ('Record dates', {'fields': ('created_at', 'updated_at')}),
    )

    @admin.display(description='Email', ordering='user__email')
    def professional_email(self, obj):
        return obj.user.email

    @admin.display(description='Name', ordering='user__last_name')
    def professional_name(self, obj):
        return obj.user.get_full_name()

    @admin.display(description='User account')
    def user_account_link(self, obj):
        if not obj.pk:
            return '-'
        url = reverse('admin:accounts_user_change', args=[obj.user_id])
        return format_html('<a href="{}">Open user account: {}</a>', url, obj.user.email)
