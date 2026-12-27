from django.urls import path

from . import views

urlpatterns = [
    path("admin/sql/", views.console, name="admin_sql"),
    path("admin/sql/<int:pk>.<str:kind>", views.as_a_file, name="admin_sql_file"),
]
