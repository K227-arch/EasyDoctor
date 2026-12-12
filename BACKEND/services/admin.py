from django.contrib import admin, messages
from django.db.models import Count, Q
from django.urls import reverse
from django.utils.html import format_html

from .models import HomeCareService, ProfessionalService, ServiceCategory


class ActivationActionsMixin:
    actions = ('activate_selected', 'deactivate_selected')

    @admin.action(description='Activate selected', permissions=['change'])
    def activate_selected(self, request, queryset):
        self._set_active(request, queryset, True)

    @admin.action(description='Deactivate selected', permissions=['change'])
    def deactivate_selected(self, request, queryset):
        self._set_active(request, queryset, False)

    def _set_active(self, request, queryset, value):
        # Save one by one so validation and updated_at apply.
        count = 0
        for obj in queryset.exclude(is_active=value):
            obj.is_active = value
            obj.save()
            count += 1
        word = 'activated' if value else 'deactivated'
        self.message_user(request, f'{count} record(s) {word}.', messages.SUCCESS)


# -- Inlines ---------------------------------------------------------------


class HomeCareServiceInline(admin.TabularInline):
    model = HomeCareService
    fields = ('name', 'description', 'is_active')
    extra = 0
    show_change_link = True


class ProfessionalServiceInline(admin.TabularInline):
    """Used on a professional's profile: the services they offer."""

    model = ProfessionalService
    fk_name = 'professional'
    fields = ('service', 'service_category', 'service_status', 'created_at')
    readonly_fields = ('service_category', 'service_status', 'created_at')
    autocomplete_fields = ('service',)  # offers only active services
    extra = 0
    verbose_name = 'home care service offered'
    verbose_name_plural = 'home care services offered'

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('service__category')

    @admin.display(description='Category')
    def service_category(self, obj):
        return obj.service.category if obj.service_id else '-'

    @admin.display(description='Catalogue status')
    def service_status(self, obj):
        if not obj.service_id:
            return '-'
        return 'Active' if obj.service.is_selectable else 'Inactive (not shown to patients)'


class ServiceProvidersInline(admin.TabularInline):
    """Used on a service: the professionals offering it."""

    model = ProfessionalService
    fk_name = 'service'
    fields = ('professional', 'created_at')
    readonly_fields = ('created_at',)
    autocomplete_fields = ('professional',)
    extra = 0
    verbose_name = 'professional offering this service'
    verbose_name_plural = 'professionals offering this service'

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('professional__user')


# -- Model admins ------------------------------------------------------------


@admin.register(ServiceCategory)
class ServiceCategoryAdmin(ActivationActionsMixin, admin.ModelAdmin):
    list_display = ('name', 'display_order', 'is_active', 'service_count', 'updated_at')
    list_editable = ('display_order', 'is_active')
    list_filter = ('is_active',)
    search_fields = ('name',)
    readonly_fields = ('created_at', 'updated_at')
    fields = ('name', 'description', 'display_order', 'is_active', 'created_at', 'updated_at')
    inlines = (HomeCareServiceInline,)
    ordering = ('display_order', 'name')

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_service_count=Count('services'))

    @admin.display(description='Services', ordering='_service_count')
    def service_count(self, obj):
        return obj._service_count


@admin.register(HomeCareService)
class HomeCareServiceAdmin(ActivationActionsMixin, admin.ModelAdmin):
    list_display = ('name', 'category', 'price', 'is_active', 'category_active', 'professional_count', 'updated_at')
    list_filter = ('is_active', 'category__is_active', 'category')
    list_editable = ('price', 'is_active')
    search_fields = ('name', 'category__name')
    list_select_related = ('category',)
    readonly_fields = ('created_at', 'updated_at')
    fields = ('category', 'name', 'description', 'price', 'is_active', 'created_at', 'updated_at')
    inlines = (ServiceProvidersInline,)
    ordering = ('category__display_order', 'category__name', 'id')

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            _professional_count=Count('professional_assignments', distinct=True),
        )

    def get_search_results(self, request, queryset, search_term):
        queryset, may_have_duplicates = super().get_search_results(request, queryset, search_term)
        # In "choose a service" autocomplete boxes, offer only selectable services.
        if request.path == reverse('admin:autocomplete'):
            queryset = queryset.filter(is_active=True, category__is_active=True)
        return queryset, may_have_duplicates

    @admin.display(description='Category active', boolean=True, ordering='category__is_active')
    def category_active(self, obj):
        return obj.category.is_active

    @admin.display(description='Professionals', ordering='_professional_count')
    def professional_count(self, obj):
        return obj._professional_count


@admin.register(ProfessionalService)
class ProfessionalServiceAdmin(admin.ModelAdmin):
    list_display = (
        'professional_name', 'professional_email', 'service', 'service_category',
        'is_service_active', 'created_at',
    )
    list_filter = ('service__category', 'service__is_active')
    search_fields = (
        'professional__user__email', 'professional__user__first_name',
        'professional__user__last_name', 'service__name', 'service__category__name',
    )
    list_select_related = ('professional__user', 'service__category')
    autocomplete_fields = ('professional', 'service')
    readonly_fields = ('professional_profile_link', 'created_at')
    fields = ('professional', 'professional_profile_link', 'service', 'created_at')

    @admin.display(description='Professional', ordering='professional__user__last_name')
    def professional_name(self, obj):
        return obj.professional.user.get_full_name()

    @admin.display(description='Email', ordering='professional__user__email')
    def professional_email(self, obj):
        return obj.professional.user.email

    @admin.display(description='Category', ordering='service__category__display_order')
    def service_category(self, obj):
        return obj.service.category

    @admin.display(description='Service active', boolean=True)
    def is_service_active(self, obj):
        return obj.service.is_selectable

    @admin.display(description='Professional profile')
    def professional_profile_link(self, obj):
        if not obj.pk:
            return '-'
        url = reverse('admin:professionals_professionalprofile_change', args=[obj.professional_id])
        return format_html('<a href="{}">Open professional profile</a>', url)
