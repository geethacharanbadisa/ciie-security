"""Teams pick a category with their idea, where the organisers name some, so that the marks can say who is best in each."""

import pgtrigger.compiler
import pgtrigger.migrations
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("teams", "0005_what_a_hackathon_asks_for"),
    ]

    operations = [
        pgtrigger.migrations.RemoveTrigger(
            model_name="teamrules",
            name="insert_insert",
        ),
        pgtrigger.migrations.RemoveTrigger(
            model_name="teamrules",
            name="update_update",
        ),
        migrations.AddField(
            model_name="teamrules",
            name="categories",
            field=models.JSONField(
                blank=True,
                db_default=[],
                default=list,
                help_text="Teams pick one of these with their idea. Empty: only an organiser or a sheet sorts them.",
            ),
        ),
        migrations.AddField(
            model_name="teamrulesevent",
            name="categories",
            field=models.JSONField(
                blank=True,
                db_default=[],
                default=list,
                help_text="Teams pick one of these with their idea. Empty: only an organiser or a sheet sorts them.",
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="teamrules",
            trigger=pgtrigger.compiler.Trigger(
                name="insert_insert",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    func='INSERT INTO "teams_teamrulesevent" ("asks_for_code", "asks_for_video", "categories", "event_id", "id", "ideas_until", "largest", "people_can_ask", "people_make_teams", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "problems_from", "smallest") VALUES (NEW."asks_for_code", NEW."asks_for_video", NEW."categories", NEW."event_id", NEW."id", NEW."ideas_until", NEW."largest", NEW."people_can_ask", NEW."people_make_teams", _pgh_attach_context(), NOW(), \'insert\', NEW."id", NEW."problems_from", NEW."smallest"); RETURN NULL;',
                    hash="5e6b2b6d8b0774185936f393d83478ffdefb967d",
                    operation="INSERT",
                    pgid="pgtrigger_insert_insert_916b2",
                    table="teams_teamrules",
                    when="AFTER",
                ),
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="teamrules",
            trigger=pgtrigger.compiler.Trigger(
                name="update_update",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    condition="WHEN (OLD.* IS DISTINCT FROM NEW.*)",
                    func='INSERT INTO "teams_teamrulesevent" ("asks_for_code", "asks_for_video", "categories", "event_id", "id", "ideas_until", "largest", "people_can_ask", "people_make_teams", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "problems_from", "smallest") VALUES (NEW."asks_for_code", NEW."asks_for_video", NEW."categories", NEW."event_id", NEW."id", NEW."ideas_until", NEW."largest", NEW."people_can_ask", NEW."people_make_teams", _pgh_attach_context(), NOW(), \'update\', NEW."id", NEW."problems_from", NEW."smallest"); RETURN NULL;',
                    hash="5fed0764aedadfedb10a1e2c929b343ba44f7bf0",
                    operation="UPDATE",
                    pgid="pgtrigger_update_update_5ed5c",
                    table="teams_teamrules",
                    when="AFTER",
                ),
            ),
        ),
    ]
