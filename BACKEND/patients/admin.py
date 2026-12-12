from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .models import PatientProfile


@admin.register(PatientProfile)
class PatientProfileAdmin(admin.ModelAdmin):
    list_display = (
        'patient_email', 'patient_name', 'gender', 'district',
        'date_of_birth', 'created_at',
    )
    list_filter = ('gender', 'district')
    search_fields = ('user__email', 'user__first_name', 'user__last_name')
    list_select_related = ('user',)
    autocomplete_fields = ('user',)  # only Patient-role users are offered
    readonly_fields = ('user_account_link', 'created_at', 'updated_at')

    fieldsets = (
        ('Linked user', {'fields': ('user', 'user_account_link')}),
        ('Patient details', {'fields': ('date_of_birth', 'gender', 'district', 'address')}),
        ('Record dates', {'fields': ('created_at', 'updated_at')}),
    )

    @admin.display(description='Email', ordering='user__email')
    def patient_email(self, obj):
        return obj.user.email

    @admin.display(description='Name', ordering='user__last_name')
    def patient_name(self, obj):
        return obj.user.get_full_name()

    @admin.display(description='User account')
    def user_account_link(self, obj):
        if not obj.pk:
            return '-'
        url = reverse('admin:accounts_user_change', args=[obj.user_id])
        return format_html('<a href="{}">Open user account: {}</a>', url, obj.user.email)
