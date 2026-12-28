from django.urls import path

from . import login_views, views

urlpatterns = [
    path("manage/<slug:slug>/emails/", views.emails, name="event_emails"),
    path("manage/<slug:slug>/emails/write/", views.write, name="event_message_write"),
    path("manage/<slug:slug>/emails/message/<int:pk>/", views.message, name="event_message"),
    path("manage/<slug:slug>/emails/message/<int:pk>/change/", views.write, name="event_message_change"),
    path("manage/<slug:slug>/emails/message/<int:pk>/do/", views.message_do, name="event_message_do"),
    path("manage/<slug:slug>/emails/by-itself/", views.by_itself, name="event_letter_by_itself"),
    path("manage/<slug:slug>/emails/ready/<slug:key>/", views.ready, name="event_letter_ready"),
    path("manage/<slug:slug>/emails/went-out/<slug:about>/", views.one_letter, name="event_letter"),
    path("manage/<slug:slug>/invites/", login_views.invites, name="event_invites"),
    path("manage/<slug:slug>/login-details/<slug:who>/", login_views.login_details, name="event_login_details"),
]
