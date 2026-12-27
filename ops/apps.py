from django.apps import AppConfig
from django.contrib.admin.apps import SimpleAdminConfig


class OpsConfig(AppConfig):
    default = True
    default_auto_field = "django.db.models.BigAutoField"
    name = "ops"
    verbose_name = "The website"


class RepairsConfig(SimpleAdminConfig):
    """Django's admin, as the pages for repairs (ops/repairs.py)."""

    default_site = "ops.repairs.RepairsSite"

    def ready(self):
        super().ready()
        from .repairs import put_in_every_table  # the tables are there only now

        put_in_every_table()
