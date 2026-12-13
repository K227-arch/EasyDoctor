"""
Grandfather existing appointments.

The column is added with False, so every appointment that already exists
keeps the earlier rules. The default then becomes True for every new
request, which follows the hospital-affiliation eligibility rule. Additive
only: no existing value is changed or removed.
"""

from django.db import migrations, models

HELP_TEXT = (
    'Whether this appointment was requested under the hospital-affiliation '
    'eligibility rule. Earlier appointments keep the earlier rules.'
)


class Migration(migrations.Migration):

    dependencies = [
        ('appointments', '0003_cancellation_record'),
    ]

    operations = [
        migrations.AddField(
            model_name='appointment',
            name='affiliation_required',
            field=models.BooleanField(default=False, editable=False, help_text=HELP_TEXT),
        ),
        migrations.AlterField(
            model_name='appointment',
            name='affiliation_required',
            field=models.BooleanField(default=True, editable=False, help_text=HELP_TEXT),
        ),
    ]
