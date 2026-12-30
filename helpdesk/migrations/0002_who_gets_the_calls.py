"""An event can leave the calls for help to its organisers and to whoever was picked for them, instead of the mentors of the teams."""

import django.db.models.deletion
import pgtrigger.compiler
import pgtrigger.migrations
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("events", "0017_a_plan_and_news_at_hackathons"),
        ("helpdesk", "0001_calls_for_help"),
        ("pghistory", "0007_auto_20250421_0444"),
    ]

    operations = [
        migrations.CreateModel(
            name="HelpRules",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("mentors_too", models.BooleanField(default=True, verbose_name="each mentor gets the calls of their own teams")),
                ("event", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="help_rules", to="events.event")),
            ],
            options={
                "verbose_name": "rules for calls for help",
                "verbose_name_plural": "rules for calls for help",
            },
        ),
        migrations.CreateModel(
            name="HelpRulesEvent",
            fields=[
                ("pgh_id", models.AutoField(primary_key=True, serialize=False)),
                ("pgh_created_at", models.DateTimeField(auto_now_add=True)),
                ("pgh_label", models.TextField(help_text="The event label.")),
                ("id", models.BigIntegerField()),
                ("mentors_too", models.BooleanField(default=True, verbose_name="each mentor gets the calls of their own teams")),
                (
                    "event",
                    models.ForeignKey(
                        db_constraint=False,
                        on_delete=django.db.models.deletion.DO_NOTHING,
                        related_name="+",
                        related_query_name="+",
                        to="events.event",
                    ),
                ),
                (
                    "pgh_context",
                    models.ForeignKey(
                        db_constraint=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name="+", to="pghistory.context"
                    ),
                ),
                (
                    "pgh_obj",
                    models.ForeignKey(
                        db_constraint=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name="events", to="helpdesk.helprules"
                    ),
                ),
            ],
            options={
                "abstract": False,
            },
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="helprules",
            trigger=pgtrigger.compiler.Trigger(
                name="insert_insert",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    func='INSERT INTO "helpdesk_helprulesevent" ("event_id", "id", "mentors_too", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id") VALUES (NEW."event_id", NEW."id", NEW."mentors_too", _pgh_attach_context(), NOW(), \'insert\', NEW."id"); RETURN NULL;',
                    hash="f894dd486755631fe1a52999f026d6c524ddfb0d",
                    operation="INSERT",
                    pgid="pgtrigger_insert_insert_18e8e",
                    table="helpdesk_helprules",
                    when="AFTER",
                ),
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="helprules",
            trigger=pgtrigger.compiler.Trigger(
                name="update_update",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    condition="WHEN (OLD.* IS DISTINCT FROM NEW.*)",
                    func='INSERT INTO "helpdesk_helprulesevent" ("event_id", "id", "mentors_too", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id") VALUES (NEW."event_id", NEW."id", NEW."mentors_too", _pgh_attach_context(), NOW(), \'update\', NEW."id"); RETURN NULL;',
                    hash="273e4f80dda3df83ef69e5f87b6905ca1f7faa38",
                    operation="UPDATE",
                    pgid="pgtrigger_update_update_1f01d",
                    table="helpdesk_helprules",
                    when="AFTER",
                ),
            ),
        ),
    ]
