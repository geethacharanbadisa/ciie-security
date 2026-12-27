from django.urls import path

from . import views

urlpatterns = [
    path("manage/<slug:slug>/how-was-it/", views.answers, name="event_feedback"),
    path("e/<slug:slug>/how-was-it/", views.say, name="say_how_it_was"),
]
