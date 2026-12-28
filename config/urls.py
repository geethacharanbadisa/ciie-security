from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("repairs/", admin.site.urls),
    # people.urls comes first so the one-box sign-in replaces allauth's pages.
    path("", include("people.urls")),
    path("accounts/", include("allauth.urls")),
    path("", include("events.urls")),
    path("", include("registrations.urls")),
    path("", include("teams.urls")),
    path("", include("times.urls")),
    path("", include("programme.urls")),
    path("", include("helpdesk.urls")),
    path("", include("attendance.urls")),
    path("door/", include("checkin.urls")),
    path("", include("access.urls")),
    path("", include("details.urls")),
    path("", include("hackathon.urls")),
    path("", include("judging.urls")),
    path("", include("uploads.urls")),
    path("", include("results.urls")),
    path("", include("feedback.urls")),
    path("", include("certificates.urls")),
    path("", include("reports.urls")),
    path("", include("notices.urls")),
    path("", include("mailer.urls")),
    path("", include("sqlconsole.urls")),
    path("", include("ops.urls")),
    path("", include("admins.urls")),
    path("", include("home.urls")),  # last: an event's own page would take manage/faculty-requests/ for itself
]
