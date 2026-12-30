"""A problem can be in a category, which its teams get then. Each event says yes or no to categories, and can ask its teams for more
links."""

import pgtrigger.compiler
import pgtrigger.migrations
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("teams", "0006_categories"),
    ]

    operations = [
        pgtrigger.migrations.RemoveTrigger(
            model_name="problem",
            name="insert_insert",
        ),
        pgtrigger.migrations.RemoveTrigger(
            model_name="problem",
            name="update_update",
        ),
        pgtrigger.migrations.RemoveTrigger(
            model_name="team",
            name="insert_insert",
        ),
        pgtrigger.migrations.RemoveTrigger(
            model_name="team",
            name="update_update",
        ),
        pgtrigger.migrations.RemoveTrigger(
            model_name="teamrules",
            name="insert_insert",
        ),
        pgtrigger.migrations.RemoveTrigger(
            model_name="teamrules",
            name="update_update",
        ),
        migrations.AddField(
            model_name="problem",
            name="category",
            field=models.CharField(
                blank=True,
                db_default="",
                help_text="One of the categories of the event. The teams that pick this problem are in it too.",
                max_length=150,
            ),
        ),
        migrations.AddField(
            model_name="problemevent",
            name="category",
            field=models.CharField(
                blank=True,
                db_default="",
                help_text="One of the categories of the event. The teams that pick this problem are in it too.",
                max_length=150,
            ),
        ),
        migrations.AddField(
            model_name="team",
            name="more_links",
            field=models.JSONField(
                blank=True, db_default=[], default=list, help_text="Those that only this event asks for: [[what it is, the web address]]."
            ),
        ),
        migrations.AddField(
            model_name="teamevent",
            name="more_links",
            field=models.JSONField(
                blank=True, db_default=[], default=list, help_text="Those that only this event asks for: [[what it is, the web address]]."
            ),
        ),
        migrations.AddField(
            model_name="teamrules",
            name="by_category",
            field=models.BooleanField(
                db_default=False,
                default=False,
                help_text="Off: the names below are kept, but nobody sees them.",
                verbose_name="every team is in a category",
            ),
        ),
        migrations.AddField(
            model_name="teamrules",
            name="more_links",
            field=models.JSONField(
                blank=True, db_default=[], default=list, help_text="What else teams can give a link to, such as their website or their photos."
            ),
        ),
        migrations.AddField(
            model_name="teamrulesevent",
            name="by_category",
            field=models.BooleanField(
                db_default=False,
                default=False,
                help_text="Off: the names below are kept, but nobody sees them.",
                verbose_name="every team is in a category",
            ),
        ),
        migrations.AddField(
            model_name="teamrulesevent",
            name="more_links",
            field=models.JSONField(
                blank=True, db_default=[], default=list, help_text="What else teams can give a link to, such as their website or their photos."
            ),
        ),
        migrations.AlterField(
            model_name="teamrules",
            name="categories",
            field=models.JSONField(
                blank=True,
                db_default=[],
                default=list,
                help_text="The names of the categories. A team gets the one of the problem that it picks, or picks one with its idea.",
            ),
        ),
        migrations.AlterField(
            model_name="teamrulesevent",
            name="categories",
            field=models.JSONField(
                blank=True,
                db_default=[],
                default=list,
                help_text="The names of the categories. A team gets the one of the problem that it picks, or picks one with its idea.",
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="problem",
            trigger=pgtrigger.compiler.Trigger(
                name="insert_insert",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    func='INSERT INTO "teams_problemevent" ("category", "details", "event_id", "id", "most_teams", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "position", "title") VALUES (NEW."category", NEW."details", NEW."event_id", NEW."id", NEW."most_teams", _pgh_attach_context(), NOW(), \'insert\', NEW."id", NEW."position", NEW."title"); RETURN NULL;',
                    hash="3a1a4724f5420f66fd801a4602abec76a2d2acbf",
                    operation="INSERT",
                    pgid="pgtrigger_insert_insert_02ed9",
                    table="teams_problem",
                    when="AFTER",
                ),
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="problem",
            trigger=pgtrigger.compiler.Trigger(
                name="update_update",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    condition="WHEN (OLD.* IS DISTINCT FROM NEW.*)",
                    func='INSERT INTO "teams_problemevent" ("category", "details", "event_id", "id", "most_teams", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "position", "title") VALUES (NEW."category", NEW."details", NEW."event_id", NEW."id", NEW."most_teams", _pgh_attach_context(), NOW(), \'update\', NEW."id", NEW."position", NEW."title"); RETURN NULL;',
                    hash="978bfc701828d1be8acd58ded02106d6c9f303c7",
                    operation="UPDATE",
                    pgid="pgtrigger_update_update_f956b",
                    table="teams_problem",
                    when="AFTER",
                ),
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="team",
            trigger=pgtrigger.compiler.Trigger(
                name="insert_insert",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    func='INSERT INTO "hackathon_teamevent" ("category", "code_link", "created_at", "event_id", "extra", "id", "idea_at", "idea_by_id", "link", "looks_for", "mentor_id", "mentor_name", "more_links", "name", "number", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "problem_id", "project_description", "project_title", "room_id", "takes_people", "video_link") VALUES (NEW."category", NEW."code_link", NEW."created_at", NEW."event_id", NEW."extra", NEW."id", NEW."idea_at", NEW."idea_by_id", NEW."link", NEW."looks_for", NEW."mentor_id", NEW."mentor_name", NEW."more_links", NEW."name", NEW."number", _pgh_attach_context(), NOW(), \'insert\', NEW."id", NEW."problem_id", NEW."project_description", NEW."project_title", NEW."room_id", NEW."takes_people", NEW."video_link"); RETURN NULL;',
                    hash="1b271f7a57844bf984106435ca707afd81bdc38e",
                    operation="INSERT",
                    pgid="pgtrigger_insert_insert_59b08",
                    table="hackathon_team",
                    when="AFTER",
                ),
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="team",
            trigger=pgtrigger.compiler.Trigger(
                name="update_update",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    condition="WHEN (OLD.* IS DISTINCT FROM NEW.*)",
                    func='INSERT INTO "hackathon_teamevent" ("category", "code_link", "created_at", "event_id", "extra", "id", "idea_at", "idea_by_id", "link", "looks_for", "mentor_id", "mentor_name", "more_links", "name", "number", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "problem_id", "project_description", "project_title", "room_id", "takes_people", "video_link") VALUES (NEW."category", NEW."code_link", NEW."created_at", NEW."event_id", NEW."extra", NEW."id", NEW."idea_at", NEW."idea_by_id", NEW."link", NEW."looks_for", NEW."mentor_id", NEW."mentor_name", NEW."more_links", NEW."name", NEW."number", _pgh_attach_context(), NOW(), \'update\', NEW."id", NEW."problem_id", NEW."project_description", NEW."project_title", NEW."room_id", NEW."takes_people", NEW."video_link"); RETURN NULL;',
                    hash="d5ca57d1310b337c38ef28655b86133f387c72ea",
                    operation="UPDATE",
                    pgid="pgtrigger_update_update_17c2b",
                    table="hackathon_team",
                    when="AFTER",
                ),
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="teamrules",
            trigger=pgtrigger.compiler.Trigger(
                name="insert_insert",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    func='INSERT INTO "teams_teamrulesevent" ("asks_for_code", "asks_for_video", "by_category", "categories", "event_id", "id", "ideas_until", "largest", "more_links", "people_can_ask", "people_make_teams", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "problems_from", "smallest") VALUES (NEW."asks_for_code", NEW."asks_for_video", NEW."by_category", NEW."categories", NEW."event_id", NEW."id", NEW."ideas_until", NEW."largest", NEW."more_links", NEW."people_can_ask", NEW."people_make_teams", _pgh_attach_context(), NOW(), \'insert\', NEW."id", NEW."problems_from", NEW."smallest"); RETURN NULL;',
                    hash="c3ba4e6b905fd53bee73fe9dcffff0f26bd6a0a8",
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
                    func='INSERT INTO "teams_teamrulesevent" ("asks_for_code", "asks_for_video", "by_category", "categories", "event_id", "id", "ideas_until", "largest", "more_links", "people_can_ask", "people_make_teams", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "problems_from", "smallest") VALUES (NEW."asks_for_code", NEW."asks_for_video", NEW."by_category", NEW."categories", NEW."event_id", NEW."id", NEW."ideas_until", NEW."largest", NEW."more_links", NEW."people_can_ask", NEW."people_make_teams", _pgh_attach_context(), NOW(), \'update\', NEW."id", NEW."problems_from", NEW."smallest"); RETURN NULL;',
                    hash="410a918af2930c1842bc1d595767fdc730cb82be",
                    operation="UPDATE",
                    pgid="pgtrigger_update_update_5ed5c",
                    table="teams_teamrules",
                    when="AFTER",
                ),
            ),
        ),
    ]
