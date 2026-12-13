"""
Test helpers: approved hospitals and affiliations, so tests can make a
professional eligible for bookings (professionals.eligibility) in one call.
Records exist only in the test database. Not a test module (the name does
not start with "test"), so the test runner doesn't collect it.
"""
from datetime import date

from .models import ApprovalStatus, Hospital, HospitalAffiliation

TEST_HOSPITAL_NAME = 'Test General Hospital'


def approved_hospital(name=TEST_HOSPITAL_NAME, district='Kampala', **overrides):
    """An approved hospital with this name and district, created on first use."""
    hospital = Hospital.objects.filter(name=name, district=district).first()
    if hospital is None:
        data = {
            'name': name,
            'district': district,
            'facility_type': Hospital.FacilityType.GENERAL_HOSPITAL,
            'email': 'info@test-hospital.example',
            'phone_number': '+256414000000',
            'address': 'Hospital Road',
            'status': ApprovalStatus.APPROVED,
        }
        data.update(overrides)
        hospital = Hospital.objects.create(**data)
    return hospital


def approve_affiliation(professional, hospital=None, **overrides):
    """An approved affiliation of the professional with an approved hospital."""
    data = {
        'hospital': hospital or approved_hospital(),
        'position': 'Medical Officer',
        'start_date': date(2024, 1, 15),
        'status': ApprovalStatus.APPROVED,
    }
    data.update(overrides)
    return HospitalAffiliation.objects.create(professional=professional, **data)
