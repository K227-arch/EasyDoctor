# Profiles created before this app existed never went through the
# "submit details -> Pending" step. Open a Pending check for each of them,
# so they enter the review queue. Nobody is verified by this migration.

from django.db import migrations


def open_pending_checks(apps, schema_editor):
    ProfessionalProfile = apps.get_model('professionals', 'ProfessionalProfile')
    ProfessionalVerification = apps.get_model('verification', 'ProfessionalVerification')
    for profile in ProfessionalProfile.objects.filter(verification_records__isnull=True):
        ProfessionalVerification.objects.create(
            professional=profile,
            registration_number=profile.registration_number,
            professional_council=profile.professional_council,
            status='pending',
            verification_method='manual_portal_check',
        )


class Migration(migrations.Migration):

    dependencies = [
        ('verification', '0001_initial'),
        ('professionals', '0001_initial'),
    ]

    operations = [
        # Reversing leaves the records in place: history is not deleted.
        migrations.RunPython(open_pending_checks, migrations.RunPython.noop),
    ]
