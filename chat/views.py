
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, get_user_model
from django.contrib.auth.decorators import login_required

from .forms import RegisterForm
from .models import ChatRoom, Message


def register_view(request):

    if request.method == "POST":
        form = RegisterForm(request.POST)

        if form.is_valid():
            user = form.save()
            login(request, user)
            return redirect("home")

    else:
        form = RegisterForm()

    return render(request, "chat/register.html", {
        "form": form
    })


@login_required
def home(request):

    User = get_user_model()

    rooms = ChatRoom.objects.filter(
        participants=request.user
    ).order_by("-created_at")

    available_users = User.objects.filter(
        is_active=True
    ).exclude(
        pk=request.user.pk
    ).order_by("username")

    return render(request, "chat/home.html", {
        "rooms": rooms,
        "available_users": available_users
    })


@login_required
def create_group(request):

    if request.method != "POST":
        return redirect("home")

    User = get_user_model()

    group_name = request.POST.get("group_name", "").strip()
    selected_ids = request.POST.getlist("participants")

    # Validate group name.
    if not group_name:
        error = "Please enter a group name."

    elif len(group_name) > 100:
        error = "Group name cannot exceed 100 characters."

    # At least one other participant is required.
    elif not selected_ids:
        error = "Select at least one person for your group."

    else:
        selected_users = list(
            User.objects.filter(
                pk__in=selected_ids,
                is_active=True
            ).exclude(
                pk=request.user.pk
            )
        )

        # Make sure every selected ID belongs to a valid user.
        if len(selected_users) != len(set(selected_ids)):
            error = "One or more selected users are invalid."

        else:
            # Create group.
            group = ChatRoom.objects.create(
                name=group_name
            )

            # Add creator and selected participants.
            group.participants.add(
                request.user,
                *selected_users
            )

            return redirect("room", room_id=group.id)

    # If validation fails, return to dashboard with the error.
    rooms = ChatRoom.objects.filter(
        participants=request.user
    ).order_by("-created_at")

    available_users = User.objects.filter(
        is_active=True
    ).exclude(
        pk=request.user.pk
    ).order_by("username")

    return render(request, "chat/home.html", {
        "rooms": rooms,
        "available_users": available_users,
        "error": error,
        "previous_group_name": group_name
    })


@login_required
def room_view(request, room_id):

    room = get_object_or_404(
        ChatRoom,
        id=room_id,
        participants=request.user
    )

    messages = room.messages.select_related(
        "sender"
    ).order_by("timestamp")

    return render(request, "chat/room.html", {
        "room": room,
        "messages": messages
    })
