from django.urls import path
from django.views.generic import RedirectView

from . import people_views, views
from .moved import moved

urlpatterns = [
    path("admin/", views.home, name="admin_home"),
    path("admin/running/", views.running, name="admin_running"),
    path("admin/changes/", views.changes, name="admin_changes"),
    path("admin/changes/<str:kind>/<int:pk>/", views.changes_of, name="admin_changes_of"),
    path("admin/people/", people_views.people, name="admin_people"),
    path("admin/people/add/", people_views.add, name="admin_person_add"),
    path("admin/people/<int:pk>/", people_views.person, name="admin_person"),
    path("admin/people/<int:pk>/details/", people_views.details, name="admin_person_details"),
    path("admin/people/<int:pk>/level/", people_views.level, name="admin_person_level"),
    path("admin/people/<int:pk>/do/", people_views.do, name="admin_person_do"),
    # The addresses of the admin that was here before.
    path("ops/status/", RedirectView.as_view(pattern_name="admin_running")),
    path("admin/events/event/add/", RedirectView.as_view(pattern_name="event_new")),
    path("admin/people/person/add/", RedirectView.as_view(pattern_name="admin_person_add")),
    path("admin/<slug:part>/<slug:table>/", moved),
    path("admin/<slug:part>/<slug:table>/<int:pk>/change/", moved),
]
