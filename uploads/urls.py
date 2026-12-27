from django.urls import path

from . import views

urlpatterns = [
    path("manage/<slug:slug>/excel/", views.start, name="upload_start"),
    path("manage/<slug:slug>/excel/<int:pk>/", views.steps, name="upload_steps"),
    path("manage/<slug:slug>/excel/<int:pk>/skipped/", views.skipped, name="upload_skipped"),
    path("manage/<slug:slug>/excel/<slug:kind>/", views.keep, name="upload_file"),
    path("manage/<slug:slug>/excel/<slug:kind>/sample/", views.sample, name="upload_sample"),
]
