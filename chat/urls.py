
from django.urls import path
from django.contrib.auth import views as auth_views

from . import views


urlpatterns = [
    path("", views.home, name="home"),

    path(
        "room/<int:room_id>/",
        views.room_view,
        name="room"
    ),

    # Day 11: File upload
    path(
        "room/<int:room_id>/upload/",
        views.upload_attachment,
        name="upload_attachment"
    ),

    path(
        "group/create/",
        views.create_group,
        name="create_group"
    ),

    path(
        "group/<int:room_id>/manage/",
        views.manage_group,
        name="manage_group"
    ),

    path(
        "register/",
        views.register_view,
        name="register"
    ),

    path(
        "login/",
        auth_views.LoginView.as_view(
            template_name="chat/login.html"
        ),
        name="login"
    ),

    path(
        "logout/",
        auth_views.LogoutView.as_view(),
        name="logout"
    ),
]
