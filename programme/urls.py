from django.urls import path

from . import views

urlpatterns = [
    path("e/<slug:slug>/today/", views.today, name="event_today"),
    path("manage/<slug:slug>/plan/", views.plan, name="day_plan"),
    path("manage/<slug:slug>/plan/change/", views.plan_change, name="day_plan_change"),
    path("manage/<slug:slug>/plan/later/", views.plan_later, name="day_plan_later"),
    path("manage/<slug:slug>/news/", views.news, name="event_news"),
    path("manage/<slug:slug>/news/<int:pk>/remove/", views.news_remove, name="event_news_remove"),
]
