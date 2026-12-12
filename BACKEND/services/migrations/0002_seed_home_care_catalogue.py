# Seeds the predefined home healthcare catalogue (9 categories, 34 services).
# Idempotent: anything that already exists is left as it is. No professional
# is assigned any service by this migration.

from django.db import migrations

from services.catalogue import seed_catalogue


def seed(apps, schema_editor):
    seed_catalogue(
        apps.get_model('services', 'ServiceCategory'),
        apps.get_model('services', 'HomeCareService'),
    )


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0001_initial'),
    ]

    operations = [
        # Reversing leaves the catalogue in place; delete it from the admin if needed.
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
