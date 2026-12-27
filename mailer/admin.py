from django.contrib import admin, messages

from .models import OutboxEmail
from .services import SECRET_KINDS, enqueue_email, try_again


@admin.register(OutboxEmail)
class OutboxEmailAdmin(admin.ModelAdmin):
    list_display = ["created_at", "to_email", "kind", "event", "status", "attempts", "sent_at"]
    list_select_related = ["event"]
    list_filter = ["status", "kind"]
    search_fields = ["to_email", "subject"]
    date_hierarchy = "created_at"
    readonly_fields = [f.name for f in OutboxEmail._meta.fields]
    actions = ["retry_now", "send_again"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.is_portal_admin

    def has_change_permission(self, request, obj=None):
        return False

    @admin.action(description="Retry failed emails now")
    def retry_now(self, request, queryset):
        n = try_again(queryset)
        self.message_user(request, f"{n} email(s) queued again. Codes, login details and what came too late are never sent again.",
                          messages.SUCCESS if n else messages.WARNING)

    @admin.action(description="Send a copy again (not for codes or login details)")
    def send_again(self, request, queryset):
        n = 0
        for email in queryset.exclude(kind__in=SECRET_KINDS):
            enqueue_email(
                to=email.to_email, subject=email.subject, text=email.text_body, html=email.html_body,
                kind=email.kind, person=email.person, event=email.event, about=email.about,
            )
            n += 1
        level = messages.SUCCESS if n else messages.WARNING
        self.message_user(request, f"{n} email(s) queued again. Codes and login details are never resent as copies; "
                          "send new login details from the event's own pages.", level)
