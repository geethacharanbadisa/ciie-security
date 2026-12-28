"""A team can give a link to its code and to a short video next to its slides, if its event asks for them. And whoever has no team
can ask one that has room to take them. A website that goes back to the version before this one goes on without these columns: the
database fills them in."""

import django.db.models.deletion
import django.utils.timezone
import pgtrigger.compiler
import pgtrigger.migrations
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("registrations", "0002_email_and_release"),
        ("teams", "0003_rules_from_the_events"),
    ]

    operations = [
        migrations.CreateModel(
            name="JoinRequest",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("words", models.CharField(blank=True, max_length=300, verbose_name="what they say about themselves")),
                ("asked_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "said_yes",
                    models.BooleanField(
                        blank=True, help_text="Empty until the leader of the team has answered.", null=True, verbose_name="the answer"
                    ),
                ),
                ("answered_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={
                "ordering": ["asked_at", "pk"],
            },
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
            model_name="team",
            name="code_link",
            field=models.URLField(blank=True, db_default="", max_length=500, verbose_name="link to its code"),
        ),
        migrations.AddField(
            model_name="team",
            name="looks_for",
            field=models.CharField(
                blank=True, db_default="", help_text="For example: somebody who can design.", max_length=200, verbose_name="who it looks for"
            ),
        ),
        migrations.AddField(
            model_name="team",
            name="takes_people",
            field=models.BooleanField(
                db_default=True,
                default=True,
                help_text="Off: its leader wants nobody to ask. The leader can still add people.",
                verbose_name="people can ask to join",
            ),
        ),
        migrations.AddField(
            model_name="team",
            name="video_link",
            field=models.URLField(blank=True, db_default="", max_length=500, verbose_name="link to its video"),
        ),
        migrations.AddField(
            model_name="teamevent",
            name="code_link",
            field=models.URLField(blank=True, db_default="", max_length=500, verbose_name="link to its code"),
        ),
        migrations.AddField(
            model_name="teamevent",
            name="looks_for",
            field=models.CharField(
                blank=True, db_default="", help_text="For example: somebody who can design.", max_length=200, verbose_name="who it looks for"
            ),
        ),
        migrations.AddField(
            model_name="teamevent",
            name="takes_people",
            field=models.BooleanField(
                db_default=True,
                default=True,
                help_text="Off: its leader wants nobody to ask. The leader can still add people.",
                verbose_name="people can ask to join",
            ),
        ),
        migrations.AddField(
            model_name="teamevent",
            name="video_link",
            field=models.URLField(blank=True, db_default="", max_length=500, verbose_name="link to its video"),
        ),
        migrations.AddField(
            model_name="teamrules",
            name="asks_for_code",
            field=models.BooleanField(db_default=False, default=False, verbose_name="teams give a link to their code"),
        ),
        migrations.AddField(
            model_name="teamrules",
            name="asks_for_video",
            field=models.BooleanField(db_default=False, default=False, verbose_name="teams give a link to a short video"),
        ),
        migrations.AddField(
            model_name="teamrules",
            name="people_can_ask",
            field=models.BooleanField(
                db_default=True,
                default=True,
                help_text="Whoever has no team sees the ones that have room and asks to join. The leader of the team says yes or no.",
                verbose_name="people can ask to join a team",
            ),
        ),
        migrations.AddField(
            model_name="teamrulesevent",
            name="asks_for_code",
            field=models.BooleanField(db_default=False, default=False, verbose_name="teams give a link to their code"),
        ),
        migrations.AddField(
            model_name="teamrulesevent",
            name="asks_for_video",
            field=models.BooleanField(db_default=False, default=False, verbose_name="teams give a link to a short video"),
        ),
        migrations.AddField(
            model_name="teamrulesevent",
            name="people_can_ask",
            field=models.BooleanField(
                db_default=True,
                default=True,
                help_text="Whoever has no team sees the ones that have room and asks to join. The leader of the team says yes or no.",
                verbose_name="people can ask to join a team",
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="team",
            trigger=pgtrigger.compiler.Trigger(
                name="insert_insert",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    func='INSERT INTO "hackathon_teamevent" ("category", "code_link", "created_at", "event_id", "extra", "id", "idea_at", "idea_by_id", "link", "looks_for", "mentor_id", "mentor_name", "name", "number", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "problem_id", "project_description", "project_title", "room_id", "takes_people", "video_link") VALUES (NEW."category", NEW."code_link", NEW."created_at", NEW."event_id", NEW."extra", NEW."id", NEW."idea_at", NEW."idea_by_id", NEW."link", NEW."looks_for", NEW."mentor_id", NEW."mentor_name", NEW."name", NEW."number", _pgh_attach_context(), NOW(), \'insert\', NEW."id", NEW."problem_id", NEW."project_description", NEW."project_title", NEW."room_id", NEW."takes_people", NEW."video_link"); RETURN NULL;',
                    hash="e6c89070de0701d02d22ecce5f64535298628585",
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
                    func='INSERT INTO "hackathon_teamevent" ("category", "code_link", "created_at", "event_id", "extra", "id", "idea_at", "idea_by_id", "link", "looks_for", "mentor_id", "mentor_name", "name", "number", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "problem_id", "project_description", "project_title", "room_id", "takes_people", "video_link") VALUES (NEW."category", NEW."code_link", NEW."created_at", NEW."event_id", NEW."extra", NEW."id", NEW."idea_at", NEW."idea_by_id", NEW."link", NEW."looks_for", NEW."mentor_id", NEW."mentor_name", NEW."name", NEW."number", _pgh_attach_context(), NOW(), \'update\', NEW."id", NEW."problem_id", NEW."project_description", NEW."project_title", NEW."room_id", NEW."takes_people", NEW."video_link"); RETURN NULL;',
                    hash="80df6fd47ac519a3cdb74e4b4a0fe54a02874b63",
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
                    func='INSERT INTO "teams_teamrulesevent" ("asks_for_code", "asks_for_video", "event_id", "id", "ideas_until", "largest", "people_can_ask", "people_make_teams", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "problems_from", "smallest") VALUES (NEW."asks_for_code", NEW."asks_for_video", NEW."event_id", NEW."id", NEW."ideas_until", NEW."largest", NEW."people_can_ask", NEW."people_make_teams", _pgh_attach_context(), NOW(), \'insert\', NEW."id", NEW."problems_from", NEW."smallest"); RETURN NULL;',
                    hash="9177f2f2f7eedea6d1ee5bddd034af16032fe35e",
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
                    func='INSERT INTO "teams_teamrulesevent" ("asks_for_code", "asks_for_video", "event_id", "id", "ideas_until", "largest", "people_can_ask", "people_make_teams", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "problems_from", "smallest") VALUES (NEW."asks_for_code", NEW."asks_for_video", NEW."event_id", NEW."id", NEW."ideas_until", NEW."largest", NEW."people_can_ask", NEW."people_make_teams", _pgh_attach_context(), NOW(), \'update\', NEW."id", NEW."problems_from", NEW."smallest"); RETURN NULL;',
                    hash="5714a1badf89c33b28bd604ec54dff54a38945b4",
                    operation="UPDATE",
                    pgid="pgtrigger_update_update_5ed5c",
                    table="teams_teamrules",
                    when="AFTER",
                ),
            ),
        ),
        migrations.AddField(
            model_name="joinrequest",
            name="registration",
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="join_requests", to="registrations.registration"),
        ),
        migrations.AddField(
            model_name="joinrequest",
            name="team",
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="join_requests", to="teams.team"),
        ),
        migrations.AddConstraint(
            model_name="joinrequest",
            constraint=models.UniqueConstraint(fields=("team", "registration"), name="ask_a_team_only_once"),
        ),
    ]
