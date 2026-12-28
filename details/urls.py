from django.urls import path

from . import views

urlpatterns = [
    path("manage/<slug:slug>/fields/", views.fields, name="event_fields"),
    path("manage/<slug:slug>/fields/add/", views.field_page, name="event_field_add"),
    path("manage/<slug:slug>/fields/<int:pk>/", views.field_page, name="event_field"),
    path("manage/<slug:slug>/fields/<int:pk>/delete/", views.field_delete, name="event_field_delete"),
]
