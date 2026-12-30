from django.urls import path

from . import views

urlpatterns = [
    path("e/<slug:slug>/my-team/help/", views.call, name="own_team_help"),
    path("e/<slug:slug>/my-team/help/solved/", views.own_solved, name="own_team_help_solved"),
    path("mentor/<slug:slug>/help/<int:pk>/", views.mentor_answers, name="mentor_help"),
    path("manage/<slug:slug>/help/", views.who_needs_help, name="event_help"),
    path("manage/<slug:slug>/help/people/", views.who_gets_the_calls, name="event_help_people"),
    path("manage/<slug:slug>/help/<int:pk>/", views.answer, name="event_help_answer"),
]
