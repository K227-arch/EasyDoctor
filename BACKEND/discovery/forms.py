from django import forms

from availability.models import kampala_now
from professionals.models import ProfessionalProfile
from services.models import HomeCareService

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 50


def _blank_choice(choices):
    return [('', 'Any')] + list(choices)


class ProfessionalSearchForm(forms.Form):
    """Validates the query-string filters of the discovery search. All are optional."""

    service = forms.ModelChoiceField(
        queryset=HomeCareService.objects.selectable(),
        required=False,
        error_messages={'invalid_choice': 'Choose an active home care service.'},
    )
    district = forms.CharField(max_length=100, required=False)
    professional_title = forms.ChoiceField(
        choices=_blank_choice(ProfessionalProfile.ProfessionalTitle.choices), required=False,
    )
    practice_type = forms.ChoiceField(
        choices=_blank_choice(ProfessionalProfile.PracticeType.choices), required=False,
    )
    available = forms.BooleanField(
        required=False, help_text='Only professionals with upcoming open slots.',
    )
    available_date = forms.DateField(
        required=False, help_text='Only professionals with open slots on this date (YYYY-MM-DD).',
    )
    page = forms.IntegerField(min_value=1, required=False)
    page_size = forms.IntegerField(min_value=1, max_value=MAX_PAGE_SIZE, required=False)

    def clean_available_date(self):
        value = self.cleaned_data.get('available_date')
        if value and value < kampala_now().date():
            raise forms.ValidationError('Choose today or a future date.')
        return value

    def clean(self):
        data = super().clean()
        data['page'] = data.get('page') or 1
        data['page_size'] = data.get('page_size') or DEFAULT_PAGE_SIZE
        return data

    def search_filters(self):
        """The cleaned values as keyword arguments for search_professionals()."""
        data = self.cleaned_data
        return {
            'service': data.get('service'),
            'district': data.get('district', ''),
            'professional_title': data.get('professional_title', ''),
            'practice_type': data.get('practice_type', ''),
            'available': data.get('available', False),
            'available_date': data.get('available_date'),
        }
