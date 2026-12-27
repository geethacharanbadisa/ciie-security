from django.urls import path

from . import views

urlpatterns = [
    path("manage/<slug:slug>/certificates/", views.certificates, name="event_certificates"),
    path("manage/<slug:slug>/certificates/who-signs/", views.who_signs, name="event_certificates_who_signs"),
    path("manage/<slug:slug>/certificates/who-signs/same/", views.same_signers, name="event_certificates_same_signers"),
    path("manage/<slug:slug>/certificates/give/", views.give, name="event_certificates_give"),
    path("manage/<slug:slug>/certificates/pdf/", views.to_print, name="event_certificates_pdf"),
    path("e/<slug:slug>/certificate/", views.own, name="own_certificate"),
    # Short, because it stands on paper and somebody types it.
    path("c/", views.check, name="certificate_look_up"),
    path("c/<str:code>/", views.check, name="certificate_check"),
    path("c/<str:code>/pdf/", views.pdf, name="certificate_pdf"),
]
