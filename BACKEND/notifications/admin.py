from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .models import Notification


class RecipientRoleFilter(admin.SimpleListFilter):
    title = 'recipient role'
    parameter_name = 'role'

    def lookups(self, request, model_admin):
        from accounts.models import User
        return User.Role.choices

    def queryset(self, request, queryset):
        return queryset.filter(recipient__role=self.value()) if self.value() else queryset


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    """
    Notifications are created by the system and kept as history, so the
    admin is read-only: no adding, editing or deleting.
    To see one person's notifications, search for their email or click the
    recipient link on any row.
    """

    list_display = ('created_at', 'recipient_link', 'notification_type', 'title', 'is_read', 'read_at')
    list_filter = ('notification_type', 'is_read', RecipientRoleFilter, 'created_at')
    search_fields = ('recipient__email', 'recipient__first_name', 'recipient__last_name', 'title')
    list_select_related = ('recipient',)
    date_hierarchy = 'created_at'
    fields = (
        'recipient', 'notification_type', 'title', 'message', 'appointment_link',
        'event_key', 'is_read', 'read_at', 'created_at',
    )
    readonly_fields = fields

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description='Recipient', ordering='recipient__email')
    def recipient_link(self, obj):
        url = reverse('admin:notifications_notification_changelist')
        return format_html('<a href="{}?recipient__id__exact={}">{}</a>', url, obj.recipient_id, obj.recipient)

    @admin.display(description='Appointment')
    def appointment_link(self, obj):
        if not obj.appointment_id:
            return '-'
        url = reverse('admin:appointments_appointment_change', args=[obj.appointment_id])
        return format_html('<a href="{}">{}</a>', url, obj.appointment)
