from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, get_user_model
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST

from .forms import RegisterForm
from .models import ChatRoom, Message


User = get_user_model()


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
    rooms = ChatRoom.objects.filter(
        participants=request.user
    ).order_by("-created_at")

    available_users = User.objects.filter(
        is_active=True
    ).exclude(
        id=request.user.id
    ).order_by("username")

    return render(request, "chat/home.html", {
        "rooms": rooms,
        "available_users": available_users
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

    participants = room.participants.all()

    available_users = User.objects.filter(
        is_active=True
    ).exclude(
        id__in=participants.values_list("id", flat=True)
    ).order_by("username")

    return render(request, "chat/room.html", {
        "room": room,
        "messages": messages,
        "participants": participants,
        "member_count": participants.count(),
        "available_users": available_users
    })


@login_required
@require_POST
def create_group(request):
    group_name = request.POST.get(
        "group_name", ""
    ).strip()

    selected_ids = request.POST.getlist("participants")

    if not group_name or len(group_name) > 100:
        return redirect("home")

    if not selected_ids:
        return redirect("home")

    if len(selected_ids) != len(set(selected_ids)):
        return redirect("home")

    selected_users = User.objects.filter(
        id__in=selected_ids,
        is_active=True
    ).exclude(
        id=request.user.id
    )

    if selected_users.count() != len(selected_ids):
        return redirect("home")

    room = ChatRoom.objects.create(name=group_name)

    room.participants.add(request.user)
    room.participants.add(*selected_users)

    return redirect("room", room_id=room.id)


@login_required
@require_POST
def manage_group(request, room_id):
    room = get_object_or_404(
        ChatRoom,
        id=room_id,
        participants=request.user
    )

    action = request.POST.get("action")

    # Rename group
    if action == "rename":
        new_name = request.POST.get(
            "group_name", ""
        ).strip()

        if new_name and len(new_name) <= 100:
            room.name = new_name
            room.save(update_fields=["name"])

        return redirect("room", room_id=room.id)

    # Add participant
    elif action == "add":
        user_id = request.POST.get("user_id")

        if not user_id:
            return redirect("room", room_id=room.id)

        user = User.objects.filter(
            id=user_id,
            is_active=True
        ).first()

        if user and not room.participants.filter(
            id=user.id
        ).exists():
            room.participants.add(user)

        return redirect("room", room_id=room.id)

    # Remove participant
    elif action == "remove":
        user_id = request.POST.get("user_id")

        if not user_id:
            return redirect("room", room_id=room.id)

        user = room.participants.filter(
            id=user_id
        ).first()

        if user:
            # Don't allow the room to become empty.
            if room.participants.count() > 1:
                room.participants.remove(user)

            # If the current user removed themselves,
            # return them to the dashboard.
            if user.id == request.user.id:
                return redirect("home")

        return redirect("room", room_id=room.id)

    return redirect("room", room_id=room.id)