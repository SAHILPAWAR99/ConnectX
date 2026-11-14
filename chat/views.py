from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, get_user_model
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.db import transaction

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
    admin_ids = list(room.admins.values_list("id", flat=True))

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
        "available_users": available_users,
        "is_admin": room.is_admin(request.user),
        "is_creator": room.created_by_id == request.user.id,
        "admin_ids": admin_ids,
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

    with transaction.atomic():
        room = ChatRoom.objects.create(
            name=group_name,
            created_by=request.user
        )

        room.participants.add(request.user)
        room.participants.add(*selected_users)
        room.admins.add(request.user)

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
    is_admin = room.is_admin(request.user)

    # Rename group: admins only
    if action == "rename":
        if not is_admin:
            return redirect("room", room_id=room.id)

        new_name = request.POST.get(
            "group_name", ""
        ).strip()

        if new_name and len(new_name) <= 100:
            room.name = new_name
            room.save(update_fields=["name"])

        return redirect("room", room_id=room.id)

    # Add participant: admins only
    elif action == "add":
        if not is_admin:
            return redirect("room", room_id=room.id)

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

    # Promote participant to admin: admins only
    elif action == "promote":
        if not is_admin:
            return redirect("room", room_id=room.id)

        user_id = request.POST.get("user_id")

        if not user_id:
            return redirect("room", room_id=room.id)

        user = room.participants.filter(
            id=user_id
        ).first()

        if user and not room.is_admin(user):
            room.admins.add(user)

        return redirect("room", room_id=room.id)

    # Transfer group ownership: current creator only, to an existing admin.
    elif action == "transfer_ownership":
        if room.created_by_id != request.user.id:
            return redirect("room", room_id=room.id)

        user_id = request.POST.get("user_id")

        if not user_id:
            return redirect("room", room_id=room.id)

        new_owner = room.participants.filter(
            id=user_id
        ).first()

        if (
            not new_owner
            or new_owner.id == request.user.id
            or not room.is_admin(new_owner)
        ):
            return redirect("room", room_id=room.id)

        with transaction.atomic():
            room.admins.add(request.user)
            room.admins.add(new_owner)
            room.created_by = new_owner
            room.save(update_fields=["created_by"])

        return redirect("room", room_id=room.id)

    # Remove participant or leave group
    elif action == "remove":
        user_id = request.POST.get("user_id")

        if not user_id:
            return redirect("room", room_id=room.id)

        user = room.participants.filter(
            id=user_id
        ).first()

        if not user:
            return redirect("room", room_id=room.id)

        is_leaving = user.id == request.user.id

        # The current owner cannot leave or be removed before transferring ownership.
        if room.created_by_id == user.id:
            return redirect("room", room_id=room.id)

        # Removing another member requires admin.
        if not is_leaving and not is_admin:
            return redirect("room", room_id=room.id)

        # Prevent the group from becoming empty.
        if room.participants.count() <= 1:
            return redirect("room", room_id=room.id)

        # Prevent the last admin from leaving or being removed.
        if room.is_admin(user) and room.admins.count() <= 1:
            return redirect("room", room_id=room.id)

        room.admins.remove(user)
        room.participants.remove(user)

        if is_leaving:
            return redirect("home")

        return redirect("room", room_id=room.id)

    return redirect("room", room_id=room.id)