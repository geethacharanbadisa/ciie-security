"""The pages that only a hackathon has: its rooms floor by floor, and what its students and mentors see of their own. The rest are
the pages of every event, and the addresses that a hackathon had for them before lead there."""

from django.urls import path
from django.views.generic import RedirectView

from . import floor_views, own_views

urlpatterns = [
    # The rooms on the day
    path("manage/<slug:slug>/hackathon/floors/", floor_views.by_floor, name="hackathon_floors"),
    path("manage/<slug:slug>/hackathon/floors/excel/", floor_views.by_floor_export, name="hackathon_floors_export"),
    path("manage/<slug:slug>/hackathon/attendance/mark/", floor_views.attendance_mark, name="hackathon_attendance_mark"),
    path("manage/<slug:slug>/hackathon/attendance/<int:pk>/undo/", floor_views.attendance_undo, name="hackathon_attendance_undo"),
    path("manage/<slug:slug>/hackathon/attendance/excel/", floor_views.attendance_export, name="hackathon_attendance_export"),
    path("volunteer/<slug:slug>/", floor_views.volunteer_today, name="hackathon_volunteer_today"),
    # What someone sees of their own
    path("me/hackathon/<slug:slug>/", own_views.my_hackathon, name="my_hackathon"),
    path("me/hackathon/<slug:slug>/team/", own_views.my_team, name="my_team"),
    path("mentor/<slug:slug>/", own_views.mentor_event, name="hackathon_mentor_event"),
]

MOVED = {  # {an address that a page had before: the page that every event has now}
    "": "event_home",
    "allocate/": "event_who_goes_where",
    "allocate-random/": "event_who_goes_where",
    "assign-rooms/": "event_who_goes_where",
    "students/": "participants",
    "students/add/": "participant_new",
    "students/clear/": "event_clear",
    "students/<int:pk>/": "participant",
    "faculty/": "event_people",
    "faculty/add/": "event_people_add",
    "faculty/<int:pk>/": "event_job",
    "<slug:who>/login-details/": "event_login_details",
    "teams/": "event_teams",
    "teams/add/": "event_team_new",
    "teams/<int:pk>/": "event_team",
    "rooms/": "event_rooms",
    "rooms/add/": "event_rooms",
    "rooms/<int:pk>/": "event_room",
    "fields/": "event_fields",
    "fields/add/": "event_field_add",
    "fields/<int:pk>/": "event_field",
    "rounds/": "event_rounds",
    "rounds/add/": "event_round_add",
    "rounds/<int:pk>/": "event_round",
    "rounds/<int:pk>/advance/": "event_who_goes_on",
    "rubric/": "rubric_settings",
    "rubric/download/": "rubric_download",
    "rubric/import/": "rubric_import",
    "allocations/": "event_judges",
    "allocations/judges/<int:pk>/": "event_judge",
    "marks/": "event_marks",
    "marks/<int:pk>/change/": "event_marks_change",
    "import/": "upload_start",
    "import/<int:pk>/": "upload_steps",
    "import/<int:pk>/skipped/": "upload_skipped",
    "template/<slug:kind>/": "upload_sample",
}
urlpatterns += [path(f"manage/<slug:slug>/hackathon/{address}", RedirectView.as_view(pattern_name=page, query_string=page == "upload_start"))
                for address, page in MOVED.items()]
