"""
The predefined EasyDoctor home healthcare catalogue.

This is the single source for the seed data: the data migration and the
`seed_home_care_services` command both use it. Edit categories and services
in the Django admin afterwards; seeding never overwrites admin changes.
"""

# (category name, [service names]) in display order. Do not add categories
# or services here without an agreed change to the catalogue.
HOME_CARE_CATALOGUE = [
    ('Elderly Care and Routine Checkups', [
        'General wellbeing assessments',
        'Routine health checkups',
        'Blood pressure and vital signs monitoring',
        'Mobility and daily living assistance',
    ]),
    ('Chronic Disease Follow-up', [
        'Diabetes monitoring',
        'Hypertension follow-up',
        'Medication adherence monitoring',
        'Routine condition assessments',
    ]),
    ('General Consultations', [
        'General medical assessments',
        'Patient consultations',
        'Minor illness assessments',
        'Medical follow-up visits',
    ]),
    ('Wound Care and Dressing', [
        'Wound cleaning',
        'Dressing changes',
        'Post-surgical wound care',
        'Wound progress monitoring',
    ]),
    ('Paediatric Care', [
        'Child wellness assessments',
        'Growth and development monitoring',
        'Routine child health checkups',
        'General paediatric consultations',
    ]),
    ('Clinical Procedures', [
        'Basic clinical procedures suitable for home settings',
        'Procedures requiring appropriate equipment and trained personnel',
        'Routine clinical care within professional scope',
    ]),
    ('Post-Discharge Reviews', [
        'Recovery assessments after hospital discharge',
        'Post-treatment follow-ups',
        'Recovery progress monitoring',
        'Medication and care plan reviews',
    ]),
    ('Injections', [
        'Prescribed intramuscular injections',
        'Prescribed subcutaneous injections',
        'Other appropriate prescribed injections',
    ]),
    ('Postpartum Care', [
        "Mother's recovery assessments",
        'Postpartum health monitoring',
        'Breastfeeding support',
        'Newborn wellbeing checks',
    ]),
]


def seed_catalogue(ServiceCategory, HomeCareService):
    """
    Create any missing catalogue categories and services. Idempotent: names
    are matched case-insensitively, and existing rows are left untouched
    (an administrator's description, order or active flag is kept).

    Takes the model classes so it works with both the real models and the
    historical models inside a migration. Uses .objects.create(), so on the
    real models full validation runs.

    Returns (categories_created, services_created).
    """
    categories_created = services_created = 0
    for order, (category_name, service_names) in enumerate(HOME_CARE_CATALOGUE, start=1):
        category = ServiceCategory.objects.filter(name__iexact=category_name).first()
        if category is None:
            category = ServiceCategory.objects.create(name=category_name, display_order=order)
            categories_created += 1
        for service_name in service_names:
            exists = HomeCareService.objects.filter(category=category, name__iexact=service_name)
            if not exists.exists():
                HomeCareService.objects.create(category=category, name=service_name)
                services_created += 1
    return categories_created, services_created
