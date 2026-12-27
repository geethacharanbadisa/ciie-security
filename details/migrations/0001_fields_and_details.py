"""The fields for details, and what was filled in, come here from the hackathon app.

No row moves. The tables keep their names, so the version before this one still runs if a deploy is rolled back. What changes is
which app Django counts them to.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

MODELS = "('fielddefinition', 'persondetails')"
# Their rights, and what the admin pages logged about them, hang on these rows.
MOVE_CONTENT_TYPES = "UPDATE django_content_type SET app_label = '{}' WHERE app_label = '{}' AND model IN " + MODELS


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('contenttypes', '0002_remove_content_type_name'),
        ('hackathon', '0028_faculty_requests_moved_out'),
        ('events', '0015_the_report_is_in_reports'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name='FieldDefinition',
                    fields=[
                        ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                        ('applies_to', models.CharField(choices=[('student', 'Students'), ('faculty', 'Faculty')], max_length=20)),
                        ('key', models.SlugField(help_text='Permanent ID, used in exports.')),
                        ('label', models.CharField(max_length=150)),
                        ('kind', models.CharField(choices=[('text', 'Short text'), ('long_text', 'Long text'), ('number', 'Number'), ('email', 'Email'), ('phone', 'Phone'), ('date', 'Date'), ('yes_no', 'Yes or no'), ('choice', 'One choice')], default='text', max_length=20, verbose_name='type')),
                        ('required', models.BooleanField(default=False)),
                        ('position', models.PositiveSmallIntegerField(default=0, verbose_name='order')),
                        ('choices', models.JSONField(blank=True, default=list, help_text='For one-choice fields.')),
                        ('builtin', models.CharField(blank=True, help_text='Set for the built-in fields stored on the person (name, email, ...).', max_length=30)),
                        ('event', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='detail_fields', to='events.event')),
                    ],
                    options={
                        'db_table': 'hackathon_fielddefinition',
                        'ordering': ['applies_to', 'position', 'id'],
                        'constraints': [models.UniqueConstraint(fields=('event', 'applies_to', 'key'), name='detail_field_key_unique')],
                    },
                ),
                migrations.CreateModel(
                    name='PersonDetails',
                    fields=[
                        ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                        ('values', models.JSONField(blank=True, default=dict)),
                        ('event', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='person_details', to='events.event')),
                        ('person', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='event_details', to=settings.AUTH_USER_MODEL)),
                    ],
                    options={
                        'verbose_name_plural': 'person details',
                        'db_table': 'hackathon_persondetails',
                        'constraints': [models.UniqueConstraint(fields=('event', 'person'), name='person_details_unique')],
                    },
                ),
            ],
        ),
        migrations.RunSQL(MOVE_CONTENT_TYPES.format("details", "hackathon"), MOVE_CONTENT_TYPES.format("hackathon", "details")),
    ]
