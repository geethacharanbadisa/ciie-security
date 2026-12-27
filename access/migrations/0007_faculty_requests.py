"""The requests to be faculty come here from the hackathon app.

No row moves. The table keeps its name, so the version before this one still runs if a deploy is rolled back. What changes is
which app Django counts it to, and with it the names of the triggers that write its history.
"""

import django.db.models.deletion
import pgtrigger.compiler
import pgtrigger.migrations
from django.conf import settings
from django.db import migrations, models

MODELS = "('facultyrequest', 'facultyrequestevent')"
# Their rights, and what the admin pages logged about them, hang on these rows.
MOVE_CONTENT_TYPES = "UPDATE django_content_type SET app_label = '{}' WHERE app_label = '{}' AND model IN " + MODELS


class Migration(migrations.Migration):

    dependencies = [
        ('contenttypes', '0002_remove_content_type_name'),
        ('hackathon', '0027_rounds_and_marks_moved_out'),
        ('access', '0006_starters'),
        ('events', '0015_the_report_is_in_reports'),
        ('pghistory', '0007_auto_20250421_0444'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name='FacultyRequest',
                    fields=[
                        ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                        ('full_name', models.CharField(max_length=150, verbose_name='name')),
                        ('employee_id', models.CharField(max_length=50, verbose_name='employee ID')),
                        ('department', models.CharField(max_length=150)),
                        ('designation', models.CharField(max_length=100)),
                        ('phone', models.CharField(max_length=20)),
                        ('status', models.CharField(choices=[('pending', 'Waiting for an admin'), ('approved', 'Approved'), ('rejected', 'Not approved')], default='pending', max_length=20)),
                        ('note', models.CharField(blank=True, help_text='It stands in the email with the answer.', max_length=500, verbose_name='line to them')),
                        ('decided_at', models.DateTimeField(blank=True, null=True)),
                        ('created_at', models.DateTimeField(auto_now_add=True)),
                        ('decided_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                        ('event', models.ForeignKey(blank=True, help_text='They become a judge there with the yes.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='faculty_requests', to='events.event', verbose_name='event to judge')),
                        ('person', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='faculty_requests', to=settings.AUTH_USER_MODEL)),
                    ],
                    options={
                        'verbose_name': 'faculty request',
                        'db_table': 'hackathon_facultyrequest',
                        'ordering': ['-created_at'],
                    },
                ),
                migrations.CreateModel(
                    name='FacultyRequestEvent',
                    fields=[
                        ('pgh_id', models.AutoField(primary_key=True, serialize=False)),
                        ('pgh_created_at', models.DateTimeField(auto_now_add=True)),
                        ('pgh_label', models.TextField(help_text='The event label.')),
                        ('id', models.BigIntegerField()),
                        ('full_name', models.CharField(max_length=150, verbose_name='name')),
                        ('employee_id', models.CharField(max_length=50, verbose_name='employee ID')),
                        ('department', models.CharField(max_length=150)),
                        ('designation', models.CharField(max_length=100)),
                        ('phone', models.CharField(max_length=20)),
                        ('status', models.CharField(choices=[('pending', 'Waiting for an admin'), ('approved', 'Approved'), ('rejected', 'Not approved')], default='pending', max_length=20)),
                        ('note', models.CharField(blank=True, help_text='It stands in the email with the answer.', max_length=500, verbose_name='line to them')),
                        ('decided_at', models.DateTimeField(blank=True, null=True)),
                        ('created_at', models.DateTimeField(auto_now_add=True)),
                        ('decided_by', models.ForeignKey(blank=True, db_constraint=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', related_query_name='+', to=settings.AUTH_USER_MODEL)),
                        ('event', models.ForeignKey(blank=True, db_constraint=False, help_text='They become a judge there with the yes.', null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', related_query_name='+', to='events.event', verbose_name='event to judge')),
                        ('person', models.ForeignKey(db_constraint=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', related_query_name='+', to=settings.AUTH_USER_MODEL)),
                        ('pgh_context', models.ForeignKey(db_constraint=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='pghistory.context')),
                        ('pgh_obj', models.ForeignKey(db_constraint=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='events', to='access.facultyrequest')),
                    ],
                    options={
                        'db_table': 'hackathon_facultyrequestevent',
                        'abstract': False,
                    },
                ),
                migrations.AddConstraint(
                    model_name='facultyrequest',
                    constraint=models.UniqueConstraint(condition=models.Q(('status', 'pending')), fields=('person',), name='one_pending_faculty_request_per_person'),
                ),
            ],
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='facultyrequest',
            trigger=pgtrigger.compiler.Trigger(name='insert_insert', sql=pgtrigger.compiler.UpsertTriggerSql(func='INSERT INTO "hackathon_facultyrequestevent" ("created_at", "decided_at", "decided_by_id", "department", "designation", "employee_id", "event_id", "full_name", "id", "note", "person_id", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "phone", "status") VALUES (NEW."created_at", NEW."decided_at", NEW."decided_by_id", NEW."department", NEW."designation", NEW."employee_id", NEW."event_id", NEW."full_name", NEW."id", NEW."note", NEW."person_id", _pgh_attach_context(), NOW(), \'insert\', NEW."id", NEW."phone", NEW."status"); RETURN NULL;', hash='14d37d6f33f25ba00dcf48e6f865676972934149', operation='INSERT', pgid='pgtrigger_insert_insert_c06d0', table='hackathon_facultyrequest', when='AFTER')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='facultyrequest',
            trigger=pgtrigger.compiler.Trigger(name='update_update', sql=pgtrigger.compiler.UpsertTriggerSql(condition='WHEN (OLD.* IS DISTINCT FROM NEW.*)', func='INSERT INTO "hackathon_facultyrequestevent" ("created_at", "decided_at", "decided_by_id", "department", "designation", "employee_id", "event_id", "full_name", "id", "note", "person_id", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "phone", "status") VALUES (NEW."created_at", NEW."decided_at", NEW."decided_by_id", NEW."department", NEW."designation", NEW."employee_id", NEW."event_id", NEW."full_name", NEW."id", NEW."note", NEW."person_id", _pgh_attach_context(), NOW(), \'update\', NEW."id", NEW."phone", NEW."status"); RETURN NULL;', hash='e995ea5da6dd414a327d24a340b10b2aa800866f', operation='UPDATE', pgid='pgtrigger_update_update_6f267', table='hackathon_facultyrequest', when='AFTER')),
        ),
        migrations.RunSQL(MOVE_CONTENT_TYPES.format("access", "hackathon"), MOVE_CONTENT_TYPES.format("hackathon", "access")),
    ]
