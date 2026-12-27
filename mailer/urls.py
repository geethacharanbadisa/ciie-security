from django.urls import path

from . import views

urlpatterns = [
    path("admin/emails/", views.emails, name="admin_emails"),
    path("admin/emails/failed/", views.failed_do, name="admin_emails_failed"),
    path("admin/emails/<int:pk>/", views.email, name="admin_email"),
]
