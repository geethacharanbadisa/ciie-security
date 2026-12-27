"""The uploaded sheets, and what their columns were, come here from the hackathon app.

No row moves. The tables keep their names, so the version before this one still runs if a deploy is rolled back. What changes is
which app Django counts them to.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

MODELS = "('importupload', 'importmapping')"
# Their rights, and what the admin pages logged about them, hang on these rows.
MOVE_CONTENT_TYPES = "UPDATE django_content_type SET app_label = '{}' WHERE app_label = '{}' AND model IN " + MODELS


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('contenttypes', '0002_remove_content_type_name'),
        ('hackathon', '0029_fields_and_details_moved_out'),
        ('events', '0015_the_report_is_in_reports'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name='ImportUpload',
                    fields=[
                        ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                        ('kind', models.CharField(max_length=20)),
                        ('filename', models.CharField(max_length=255)),
                        ('content', models.BinaryField()),
                        ('created_at', models.DateTimeField(auto_now_add=True)),
                        ('mapping', models.JSONField(blank=True, default=dict, help_text='Target field to column index, as last chosen.')),
                        ('sheet_name', models.CharField(blank=True, help_text='Empty: the first sheet.', max_length=100)),
                        ('constants', models.JSONField(blank=True, default=dict, help_text='Fields not in the sheet, with one value for every row.')),
                        ('header_row', models.PositiveIntegerField(default=0, help_text='1-based row holding the column names. 0: the first non-empty row.')),
                        ('result', models.JSONField(blank=True, default=dict, help_text='Summary and skipped rows, once imported.')),
                        ('imported_at', models.DateTimeField(blank=True, null=True)),
                        ('options', models.JSONField(blank=True, default=dict, help_text='Choices on the column step, e.g. how teams are formed.')),
                        ('event', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='events.event')),
                        ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to=settings.AUTH_USER_MODEL)),
                    ],
                    options={
                        'verbose_name': 'uploaded sheet',
                        'db_table': 'hackathon_importupload',
                    },
                ),
                migrations.CreateModel(
                    name='ImportMapping',
                    fields=[
                        ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                        ('kind', models.CharField(max_length=20)),
                        ('mapping', models.JSONField(default=dict, help_text='Target field to Excel header text.')),
                        ('event', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='events.event')),
                    ],
                    options={
                        'verbose_name': 'remembered columns',
                        'verbose_name_plural': 'remembered columns',
                        'db_table': 'hackathon_importmapping',
                        'constraints': [models.UniqueConstraint(fields=('event', 'kind'), name='import_mapping_unique')],
                    },
                ),
            ],
        ),
        migrations.RunSQL(MOVE_CONTENT_TYPES.format("uploads", "hackathon"), MOVE_CONTENT_TYPES.format("hackathon", "uploads")),
    ]
