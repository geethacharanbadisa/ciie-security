"""Repairs: every table of the website as it stands in the database, for the day when none of its pages helps. This is Django's own
admin, open to main admins only. A row can be looked at and put right there. Rows are neither added nor deleted: the pages of the
website do that, and look after everything that goes with a row."""

from pathlib import Path

from allauth.account.models import EmailAddress
from django.apps import apps
from django.conf import settings
from django.contrib import admin
from django.contrib.auth import logout
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.db import models
from django.shortcuts import redirect
from django.urls import reverse
from pghistory.models import Event as HistoryRow

from .secrets import SECRET_COLUMN

# To look at only. People are corrected on their own page, which also looks after the addresses that open an account; the others are
# notes of what happened.
ONLY_TO_LOOK_AT = {"people.Person", "account.EmailAddress", "checkin.ScanLog", "ops.BackupRun", "ops.Heartbeat", "sqlconsole.SqlRun"}
IN_THE_LIST = ("event", "person", "registration", "kind", "status", "starts_at", "created_at", "at")


class RepairsSite(admin.AdminSite):
    site_header = "Repairs"
    site_title = "KL-CIIE repairs"
    index_title = "Every table"
    site_url = "/admin/"

    def has_permission(self, request):
        return request.user.is_active and request.user.is_superuser

    def login(self, request, extra_context=None):
        """The website has one page to sign in. Whoever has signed in, and still isn't let in, doesn't belong here."""
        if request.user.is_authenticated:
            if not self.has_permission(request):
                raise PermissionDenied
            return redirect("admin:index")
        return redirect_to_login(request.GET.get("next") or reverse("admin:index"))

    def logout(self, request, extra_context=None):
        if request.method == "POST":
            logout(request)
        return redirect("home")

    def password_change(self, request, extra_context=None):
        return redirect("password_change")


class Table(admin.ModelAdmin):
    """One table."""

    list_per_page = 50
    show_full_result_count = False
    view_on_site = False

    def __init__(self, model, site):
        fields = [field for field in model._meta.concrete_fields if not SECRET_COLUMN.search(field.name) and not isinstance(field, models.BinaryField)]
        text = [field.name for field in fields if isinstance(field, (models.CharField, models.TextField)) and not field.choices]
        self.exclude = [field.name for field in model._meta.concrete_fields if field not in fields] + [field.name for field in model._meta.many_to_many]
        self.raw_id_fields = [field.name for field in fields if field.is_relation]
        self.readonly_fields = [field.name for field in fields if not field.editable]
        self.list_display = ["pk", "__str__", *(field.name for field in fields if field.name in IN_THE_LIST)]
        self.list_select_related = self.raw_id_fields or False
        self.list_filter = [field.name for field in fields if field.choices or isinstance(field, models.BooleanField) or field.name == "event"]
        self.search_fields = text + [f"{field.name}__{name}" for field in fields if field.related_model is apps.get_model(settings.AUTH_USER_MODEL)
                                     for name in ("full_name", "email", "student_id")]
        super().__init__(model, site)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return self.opts.label not in ONLY_TO_LOOK_AT and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return False


def put_in_every_table() -> None:
    """Every table of the website's own parts except the change history, which has pages of its own, and the addresses that open an account."""
    ours = [model for part in apps.get_app_configs() if Path(part.path).parent == settings.BASE_DIR for model in part.get_models()]
    admin.site.register([model for model in ours if not issubclass(model, HistoryRow)] + [EmailAddress], Table)
