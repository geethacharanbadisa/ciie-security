from django.urls import path

from . import views

urlpatterns = [
    path("manage/<slug:slug>/report/", views.report, name="event_report"),
    path("manage/<slug:slug>/report/details/", views.names, name="event_report_names"),
    path("manage/<slug:slug>/report/words/", views.words, name="event_report_words"),
    path("manage/<slug:slug>/report/word/", views.word, name="event_report_word"),
    path("manage/<slug:slug>/report/handed-in/", views.hand_in, name="event_report_hand_in"),
]
