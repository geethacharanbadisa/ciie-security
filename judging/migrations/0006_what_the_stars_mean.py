"""What 1, 2, 3, 4 and 5 stars stand for at a line of a mark sheet, so that the judges pick from words. The version before this one
doesn't know the column: it has a default in the database, so that version still adds lines."""

import pgtrigger.compiler
import pgtrigger.migrations
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("judging", "0005_written_down"),
    ]

    operations = [
        pgtrigger.migrations.RemoveTrigger(
            model_name="criterion",
            name="insert_insert",
        ),
        pgtrigger.migrations.RemoveTrigger(
            model_name="criterion",
            name="update_update",
        ),
        migrations.AddField(
            model_name="criterion",
            name="options",
            field=models.JSONField(
                blank=True, db_default=[], default=list, help_text="What 1 to 5 stars stand for, as five texts, or nothing at all."
            ),
        ),
        migrations.AddField(
            model_name="criterionevent",
            name="options",
            field=models.JSONField(
                blank=True, db_default=[], default=list, help_text="What 1 to 5 stars stand for, as five texts, or nothing at all."
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="criterion",
            trigger=pgtrigger.compiler.Trigger(
                name="insert_insert",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    func='INSERT INTO "hackathon_criterionevent" ("description", "id", "label", "max_marks", "options", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "position", "round_id", "strong_text", "tag", "weak_text") VALUES (NEW."description", NEW."id", NEW."label", NEW."max_marks", NEW."options", _pgh_attach_context(), NOW(), \'insert\', NEW."id", NEW."position", NEW."round_id", NEW."strong_text", NEW."tag", NEW."weak_text"); RETURN NULL;',
                    hash="ab89eccbf1f9fe16e850269e2642a2232d478212",
                    operation="INSERT",
                    pgid="pgtrigger_insert_insert_8ee08",
                    table="hackathon_criterion",
                    when="AFTER",
                ),
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="criterion",
            trigger=pgtrigger.compiler.Trigger(
                name="update_update",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    condition="WHEN (OLD.* IS DISTINCT FROM NEW.*)",
                    func='INSERT INTO "hackathon_criterionevent" ("description", "id", "label", "max_marks", "options", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "position", "round_id", "strong_text", "tag", "weak_text") VALUES (NEW."description", NEW."id", NEW."label", NEW."max_marks", NEW."options", _pgh_attach_context(), NOW(), \'update\', NEW."id", NEW."position", NEW."round_id", NEW."strong_text", NEW."tag", NEW."weak_text"); RETURN NULL;',
                    hash="0fa7804d55a5f23213ae166177299d8251a79cd4",
                    operation="UPDATE",
                    pgid="pgtrigger_update_update_463fa",
                    table="hackathon_criterion",
                    when="AFTER",
                ),
            ),
        ),
    ]
