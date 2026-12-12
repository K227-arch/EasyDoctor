from django.contrib import admin

from .models import BookingPayment


@admin.register(BookingPayment)
class BookingPaymentAdmin(admin.ModelAdmin):
    """Read-only: payments are records of what MakyPay reported."""

    list_display = (
        'created_at', 'patient', 'professional', 'service', 'amount', 'status',
        'has_appointment', 'needs_attention',
    )
    list_filter = ('status', 'created_at')
    search_fields = (
        'reference', 'provider_uuid', 'phone_number',
        'patient__user__email', 'professional__user__email',
    )
    list_select_related = ('patient__user', 'professional__user', 'service')
    date_hierarchy = 'created_at'
    fieldsets = (
        ('Payment', {'fields': (
            'reference', 'status', 'amount', 'service_price', 'fee_percent', 'phone_number',
            'fee_terms_accepted_at', 'paid_at',
            'provider_uuid', 'provider_status', 'failure_reason', 'last_checked_at',
        )}),
        ('Booking', {'fields': (
            'patient', 'professional', 'service', 'slot', 'address', 'district',
            'contact_number', 'notes', 'appointment', 'booking_error',
        )}),
        ('Record', {'fields': ('created_at', 'updated_at')}),
    )

    def get_readonly_fields(self, request, obj=None):
        return [field.name for field in self.model._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description='Appointment made', boolean=True)
    def has_appointment(self, obj):
        return obj.appointment_id is not None

    @admin.display(description='Needs attention', boolean=True)
    def needs_attention(self, obj):
        return obj.needs_attention
