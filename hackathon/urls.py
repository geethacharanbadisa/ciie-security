from django.urls import path
from django.views.generic import RedirectView

from . import floor_views, judging_views, own_views, people_views, team_views, views

urlpatterns = [
    # The overview, and the buttons on it
    path("manage/<slug:slug>/hackathon/", views.dashboard, name="hackathon_dashboard"),
    path("manage/<slug:slug>/hackathon/allocate/", views.allocate, name="hackathon_allocate"),
    path("manage/<slug:slug>/hackathon/teams/<int:pk>/room/", views.move_team, name="hackathon_move_team"),
    path("manage/<slug:slug>/hackathon/logins/", views.logins, name="hackathon_logins"),
    path("manage/<slug:slug>/hackathon/add-faculty/", views.add_faculty, name="hackathon_add_faculty"),
    # Students and faculty
    path("manage/<slug:slug>/hackathon/students/", people_views.students, name="hackathon_manage_students"),
    path("manage/<slug:slug>/hackathon/students/ticked/", people_views.students_bulk, name="hackathon_manage_students_bulk"),
    path("manage/<slug:slug>/hackathon/students/add/", people_views.student_add, name="hackathon_manage_student_add"),
    path("manage/<slug:slug>/hackathon/students/<int:pk>/", people_views.student_edit, name="hackathon_manage_student_edit"),
    path("manage/<slug:slug>/hackathon/students/<int:pk>/delete/", people_views.student_remove, name="hackathon_manage_student_remove"),
    path("manage/<slug:slug>/hackathon/faculty/", people_views.faculty, name="hackathon_manage_faculty"),
    path("manage/<slug:slug>/hackathon/faculty/ticked/", people_views.faculty_bulk, name="hackathon_manage_faculty_bulk"),
    path("manage/<slug:slug>/hackathon/faculty/add/", people_views.faculty_add, name="hackathon_manage_faculty_add"),
    path("manage/<slug:slug>/hackathon/faculty/<int:pk>/", people_views.faculty_edit, name="hackathon_manage_faculty_edit"),
    path("manage/<slug:slug>/hackathon/faculty/<int:pk>/delete/", people_views.faculty_remove, name="hackathon_manage_faculty_remove"),
    # Teams and rooms
    path("manage/<slug:slug>/hackathon/teams/", team_views.teams, name="hackathon_manage_teams"),
    path("manage/<slug:slug>/hackathon/teams/ticked/", team_views.teams_bulk, name="hackathon_manage_teams_bulk"),
    path("manage/<slug:slug>/hackathon/teams/add/", team_views.team_edit, name="hackathon_manage_team_add"),
    path("manage/<slug:slug>/hackathon/teams/add-students/", team_views.add_to_team, name="hackathon_add_to_team"),
    path("manage/<slug:slug>/hackathon/teams/lock/", team_views.teams_lock, name="hackathon_teams_lock"),
    path("manage/<slug:slug>/hackathon/teams/one-person/", team_views.one_person_teams, name="hackathon_one_person_teams"),
    path("manage/<slug:slug>/hackathon/teams/<int:pk>/", team_views.team_edit, name="hackathon_manage_team_edit"),
    path("manage/<slug:slug>/hackathon/teams/<int:pk>/delete/", team_views.team_delete, name="hackathon_manage_team_delete"),
    path("manage/<slug:slug>/hackathon/rooms/", team_views.rooms, name="hackathon_manage_rooms"),
    path("manage/<slug:slug>/hackathon/rooms/add/", team_views.room_edit, name="hackathon_manage_room_add"),
    path("manage/<slug:slug>/hackathon/rooms/<int:pk>/", team_views.room_edit, name="hackathon_manage_room_edit"),
    path("manage/<slug:slug>/hackathon/rooms/<int:pk>/delete/", team_views.room_delete, name="hackathon_manage_room_delete"),
    path("manage/<slug:slug>/hackathon/assign-rooms/", team_views.rooms_plan, name="hackathon_rooms_plan"),
    # Rounds, who marks what, and the marks
    path("manage/<slug:slug>/hackathon/rounds/", judging_views.rounds, name="hackathon_manage_rounds"),
    path("manage/<slug:slug>/hackathon/rounds/add/", judging_views.round_edit, name="hackathon_manage_round_add"),
    path("manage/<slug:slug>/hackathon/rounds/<int:pk>/", judging_views.round_edit, name="hackathon_manage_round_edit"),
    path("manage/<slug:slug>/hackathon/rounds/<int:pk>/delete/", judging_views.round_delete, name="hackathon_manage_round_delete"),
    path("manage/<slug:slug>/hackathon/rounds/<int:pk>/advance/", judging_views.advance_teams, name="hackathon_advance"),
    # After the two above: any other word is for the buttons of the overview.
    path("manage/<slug:slug>/hackathon/rounds/<int:pk>/<slug:action>/", views.round_action, name="hackathon_round_action"),
    path("manage/<slug:slug>/hackathon/allocations/", judging_views.allocations, name="hackathon_manage_allocations"),
    path("manage/<slug:slug>/hackathon/allocations/clear/", judging_views.allocations_clear, name="hackathon_manage_allocations_clear"),
    path("manage/<slug:slug>/hackathon/allocations/teams/", judging_views.allocate_teams, name="hackathon_allocate_teams"),
    path("manage/<slug:slug>/hackathon/allocations/<int:pk>/delete/", judging_views.allocation_delete, name="hackathon_manage_allocation_delete"),
    path("manage/<slug:slug>/hackathon/allocate-random/", judging_views.random_allocate, name="hackathon_random_allocate"),
    path("manage/<slug:slug>/hackathon/marks/", judging_views.marks, name="hackathon_marks"),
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
    # The addresses of pages that every event has now, in the modules that they belong to.
    path("manage/<slug:slug>/hackathon/fields/", RedirectView.as_view(pattern_name="event_fields")),
    path("manage/<slug:slug>/hackathon/fields/add/", RedirectView.as_view(pattern_name="event_field_add")),
    path("manage/<slug:slug>/hackathon/fields/<int:pk>/", RedirectView.as_view(pattern_name="event_field")),
    path("manage/<slug:slug>/hackathon/rubric/", RedirectView.as_view(pattern_name="rubric_settings")),
    path("manage/<slug:slug>/hackathon/rubric/download/", RedirectView.as_view(pattern_name="rubric_download")),
    path("manage/<slug:slug>/hackathon/rubric/import/", RedirectView.as_view(pattern_name="rubric_import")),
    path("manage/<slug:slug>/hackathon/students/clear/", RedirectView.as_view(pattern_name="event_clear")),
    path("manage/<slug:slug>/hackathon/<slug:who>/login-details/", RedirectView.as_view(pattern_name="event_login_details")),
    path("manage/<slug:slug>/hackathon/marks/<int:pk>/change/", RedirectView.as_view(pattern_name="event_marks_change")),
    path("manage/<slug:slug>/hackathon/allocations/judges/<int:pk>/", RedirectView.as_view(pattern_name="event_judge")),
    path("manage/<slug:slug>/hackathon/import/", RedirectView.as_view(pattern_name="upload_start", query_string=True)),
    path("manage/<slug:slug>/hackathon/import/<int:pk>/", RedirectView.as_view(pattern_name="upload_steps")),
    path("manage/<slug:slug>/hackathon/import/<int:pk>/skipped/", RedirectView.as_view(pattern_name="upload_skipped")),
    path("manage/<slug:slug>/hackathon/template/<slug:kind>/", RedirectView.as_view(pattern_name="upload_sample")),
]
