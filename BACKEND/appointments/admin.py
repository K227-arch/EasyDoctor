from django import forms
from django.contrib import admin
from django.db import transaction
from django.urls import reverse
from django.utils.html import format_html

from notifications import events as notify

from .models import Appointment, AppointmentStatus, CancelledBy


class AppointmentAdminForm(forms.ModelForm):
    class Meta:
        model = Appointment
        fields = '__all__'

    def clean(self):
        data = super().clean()
        newly_cancelled = (
            data.get('status') == AppointmentStatus.CANCELLED
            and self.instance.status != AppointmentStatus.CANCELLED
        )
        if newly_cancelled:
            # Cancelling here is recorded as an administrator cancellation,
            # which needs a reason (checked by the model).
            self.instance.cancelled_by = CancelledBy.ADMINISTRATOR
        return data


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    """
    Administrators can view all appointments and change their status or
    visit details. Status changes follow the same rules as everywhere else
    (e.g. a Cancelled appointment cannot be reopened). Who, what and when are
    fixed after booking, and appointments are never deleted.
    """

    list_display = (
        'date', 'start_time', 'end_time', 'patient_name', 'professional_name',
        'service', 'district', 'status', 'created_at',
    )
    form = AppointmentAdminForm
    list_filter = ('status', 'cancelled_by', 'date', 'service__category')
    search_fields = (
        'patient__user__first_name', 'patient__user__last_name', 'patient__user__email',
        'professional__user__first_name', 'professional__user__last_name',
        'professional__user__email', 'service__name', 'district',
    )
    date_hierarchy = 'date'
    list_select_related = ('patient__user', 'professional__user', 'service')
    autocomplete_fields = ('patient', 'professional', 'service', 'slot')
    readonly_fields = (
        'date', 'start_time', 'end_time', 'patient_link', 'professional_link',
        'cancelled_by', 'cancelled_at', 'created_at', 'updated_at',
    )
    fieldsets = (
        ('Who', {'fields': ('patient', 'patient_link', 'professional', 'professional_link')}),
        ('What and when (Africa/Kampala)', {
            'fields': ('service', 'slot', 'date', 'start_time', 'end_time'),
        }),
        ('Home visit', {'fields': ('address', 'district', 'contact_number', 'notes')}),
        ('Status', {'fields': ('status', 'created_at', 'updated_at')}),
        ('Cancellation', {
            'fields': ('cancellation_reason', 'cancelled_by', 'cancelled_at'),
            'description': 'A reason is required when an administrator cancels.',
        }),
    )

    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj))
        if obj is not None:
            # Fixed once booked; cancel and rebook to change them.
            fields += ['patient', 'professional', 'service', 'slot']
        return fields

    def save_model(self, request, obj, form, change):
        # Runs only after the form (and so the model's rules) has accepted the
        # change. The notifications share the save's transaction, so they
        # exist only if the cancellation is saved.
        with transaction.atomic():
            was_cancelled = change and Appointment.objects.filter(
                pk=obj.pk, status=AppointmentStatus.CANCELLED,
            ).exists()
            super().save_model(request, obj, form, change)
            if (obj.status == AppointmentStatus.CANCELLED and not was_cancelled
                    and obj.cancelled_by == CancelledBy.ADMINISTRATOR):
                notify.appointment_cancelled_by_administrator(obj)

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description='Patient', ordering='patient__user__last_name')
    def patient_name(self, obj):
        return obj.patient.user.get_full_name()

    @admin.display(description='Professional', ordering='professional__user__last_name')
    def professional_name(self, obj):
        return obj.professional.user.get_full_name()

    @admin.display(description='Patient profile')
    def patient_link(self, obj):
        if not obj.pk:
            return '-'
        url = reverse('admin:patients_patientprofile_change', args=[obj.patient_id])
        return format_html('<a href="{}">{}</a>', url, obj.patient.user)

    @admin.display(description='Professional profile')
    def professional_link(self, obj):
        if not obj.pk:
            return '-'
        url = reverse('admin:professionals_professionalprofile_change', args=[obj.professional_id])
        return format_html('<a href="{}">{}</a>', url, obj.professional.user)
