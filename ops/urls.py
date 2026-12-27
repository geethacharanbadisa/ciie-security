from django.urls import path

from . import views

urlpatterns = [
    path("admin/switches/", views.switches, name="admin_switches"),
]
