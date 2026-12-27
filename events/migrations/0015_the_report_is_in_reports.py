"""What the report of an event says is in a table of its own now (reports/), and the day and the time come from the event itself.

The columns stay in the database, with a value for the rows that no longer name them: after a rollback the version before this one
still finds them there.
"""

import pgtrigger.compiler
import pgtrigger.migrations
from django.db import migrations, models

TABLES = ("event", "eventevent")
LONGEST = {"unit": 120, "academic_year": 20, "faculty_in_charge_name": 150, "faculty_in_charge_id": 50, "student_lead_name": 150,
           "student_lead_id": 50, "time_slot": 100, "report_status": 20}


def _with_a_value(name):
    return models.CharField(max_length=LONGEST[name], blank=True, db_default="draft" if name == "report_status" else "")


class Migration(migrations.Migration):

    dependencies = [
        ("events", "0014_the_jury_stays_hidden"),
        ("reports", "0002_from_the_events"),
    ]

    operations = [
        pgtrigger.migrations.RemoveTrigger(
            model_name="event",
            name="insert_insert",
        ),
        pgtrigger.migrations.RemoveTrigger(
            model_name="event",
            name="update_update",
        ),
        *[migrations.AlterField(table, name, _with_a_value(name)) for table in TABLES for name in LONGEST],
        migrations.SeparateDatabaseAndState(state_operations=[migrations.RemoveField(table, name) for table in TABLES for name in LONGEST]),
        pgtrigger.migrations.AddTrigger(
            model_name="event",
            trigger=pgtrigger.compiler.Trigger(
                name="insert_insert",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    func='INSERT INTO "events_eventevent" ("asked_at", "asked_by_id", "blocks", "created_at", "description", "door_token", "earns_points", "ends_at", "form_version", "id", "is_practice", "kind", "kl_only", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "points_note", "registration_closes_at", "registration_enabled", "registration_opens_at", "seats", "sent_back_note", "slug", "starts_at", "status", "summary", "title", "venue", "walk_in") VALUES (NEW."asked_at", NEW."asked_by_id", NEW."blocks", NEW."created_at", NEW."description", NEW."door_token", NEW."earns_points", NEW."ends_at", NEW."form_version", NEW."id", NEW."is_practice", NEW."kind", NEW."kl_only", _pgh_attach_context(), NOW(), \'insert\', NEW."id", NEW."points_note", NEW."registration_closes_at", NEW."registration_enabled", NEW."registration_opens_at", NEW."seats", NEW."sent_back_note", NEW."slug", NEW."starts_at", NEW."status", NEW."summary", NEW."title", NEW."venue", NEW."walk_in"); RETURN NULL;',
                    hash="06fee1eb96aa74a04fbd14122218b0c29f80efdd",
                    operation="INSERT",
                    pgid="pgtrigger_insert_insert_82b94",
                    table="events_event",
                    when="AFTER",
                ),
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="event",
            trigger=pgtrigger.compiler.Trigger(
                name="update_update",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    condition='WHEN (OLD."asked_at" IS DISTINCT FROM (NEW."asked_at") OR OLD."asked_by_id" IS DISTINCT FROM (NEW."asked_by_id") OR OLD."blocks" IS DISTINCT FROM (NEW."blocks") OR OLD."created_at" IS DISTINCT FROM (NEW."created_at") OR OLD."description" IS DISTINCT FROM (NEW."description") OR OLD."door_token" IS DISTINCT FROM (NEW."door_token") OR OLD."earns_points" IS DISTINCT FROM (NEW."earns_points") OR OLD."ends_at" IS DISTINCT FROM (NEW."ends_at") OR OLD."form_version" IS DISTINCT FROM (NEW."form_version") OR OLD."id" IS DISTINCT FROM (NEW."id") OR OLD."is_practice" IS DISTINCT FROM (NEW."is_practice") OR OLD."kind" IS DISTINCT FROM (NEW."kind") OR OLD."kl_only" IS DISTINCT FROM (NEW."kl_only") OR OLD."points_note" IS DISTINCT FROM (NEW."points_note") OR OLD."registration_closes_at" IS DISTINCT FROM (NEW."registration_closes_at") OR OLD."registration_enabled" IS DISTINCT FROM (NEW."registration_enabled") OR OLD."registration_opens_at" IS DISTINCT FROM (NEW."registration_opens_at") OR OLD."seats" IS DISTINCT FROM (NEW."seats") OR OLD."sent_back_note" IS DISTINCT FROM (NEW."sent_back_note") OR OLD."slug" IS DISTINCT FROM (NEW."slug") OR OLD."starts_at" IS DISTINCT FROM (NEW."starts_at") OR OLD."status" IS DISTINCT FROM (NEW."status") OR OLD."summary" IS DISTINCT FROM (NEW."summary") OR OLD."title" IS DISTINCT FROM (NEW."title") OR OLD."venue" IS DISTINCT FROM (NEW."venue") OR OLD."walk_in" IS DISTINCT FROM (NEW."walk_in"))',
                    func='INSERT INTO "events_eventevent" ("asked_at", "asked_by_id", "blocks", "created_at", "description", "door_token", "earns_points", "ends_at", "form_version", "id", "is_practice", "kind", "kl_only", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "points_note", "registration_closes_at", "registration_enabled", "registration_opens_at", "seats", "sent_back_note", "slug", "starts_at", "status", "summary", "title", "venue", "walk_in") VALUES (NEW."asked_at", NEW."asked_by_id", NEW."blocks", NEW."created_at", NEW."description", NEW."door_token", NEW."earns_points", NEW."ends_at", NEW."form_version", NEW."id", NEW."is_practice", NEW."kind", NEW."kl_only", _pgh_attach_context(), NOW(), \'update\', NEW."id", NEW."points_note", NEW."registration_closes_at", NEW."registration_enabled", NEW."registration_opens_at", NEW."seats", NEW."sent_back_note", NEW."slug", NEW."starts_at", NEW."status", NEW."summary", NEW."title", NEW."venue", NEW."walk_in"); RETURN NULL;',
                    hash="0a48c58e9fcdd9d0c42d17c89036be5cc0884278",
                    operation="UPDATE",
                    pgid="pgtrigger_update_update_73f59",
                    table="events_event",
                    when="AFTER",
                ),
            ),
        ),
    ]
