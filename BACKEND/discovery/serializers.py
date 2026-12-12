"""
Turn discovered professionals into plain dictionaries for JSON responses.

Only information the system actually holds is returned. Contact details
(email, phone, practice address) and registration numbers are left out.
Expects profiles loaded with search.with_discovery_details().
"""

from availability.models import KAMPALA


def _time(value):
    return value.strftime('%H:%M')


def professional_result(profile, request):
    verification = profile.discovery_verifications[0] if profile.discovery_verifications else None
    picture = profile.profile_picture
    return {
        'id': profile.pk,
        'name': profile.user.get_full_name(),
        'profile_picture_url': request.build_absolute_uri(picture.url) if picture else None,
        'professional_title': {
            'value': profile.professional_title,
            'label': profile.get_professional_title_display(),
        },
        'qualification': profile.qualification,
        'years_of_experience': profile.years_of_experience,
        'district': profile.district,
        'practice_type': {
            'value': profile.practice_type,
            'label': profile.get_practice_type_display(),
        },
        'bio': profile.bio,
        'hospital_affiliations': [
            {
                'hospital': a.hospital.name,
                'facility_type': a.hospital.get_facility_type_display(),
                'district': a.hospital.district,
                'position': a.position,
                'department': a.department,
            }
            for a in profile.discovery_affiliations
        ],
        'services': [
            {
                'id': a.service.pk,
                'name': a.service.name,
                'category': {'id': a.service.category.pk, 'name': a.service.category.name},
            }
            for a in profile.discovery_services
        ],
        'verification': {
            'status': 'verified',
            'label': 'Verified',
            'verified_on': (
                verification.checked_at.astimezone(KAMPALA).date().isoformat()
                if verification and verification.checked_at else None
            ),
            'licence_expiry_date': (
                verification.licence_expiry_date.isoformat()
                if verification and verification.licence_expiry_date else None
            ),
        },
        'available_slots': [
            {
                'id': s.pk,
                'date': s.date.isoformat(),
                'start_time': _time(s.start_time),
                'end_time': _time(s.end_time),
            }
            for s in profile.discovery_slots
        ],
        'timezone': 'Africa/Kampala',
    }
