from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, get_user_model
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.db import transaction

from .forms import RegisterForm
from .models import ChatRoom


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

    return render(request, "chat/register.html", {"form": form})


@login_required
def home(request):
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
    })


@login_required
def room_view(request, room_id):
    room = get_object_or_404(
        ChatRoom.objects.prefetch_related("participants", "admins"),
        pk=room_id,
        participants=request.user,
    )

    messages = room.messages.select_related(
        "sender"
    ).order_by("timestamp")

    participants = room.participants.all()
    admin_ids = list(room.admins.values_list("pk", flat=True))

    available_users = User.objects.filter(
        is_active=True
    ).exclude(
        pk__in=participants.values_list("pk", flat=True)
    ).order_by("username")

    return render(request, "chat/room.html", {
        "room": room,
        "messages": messages,
        "participants": participants,
        "member_count": participants.count(),
        "available_users": available_users,
        "is_admin": room.is_admin(request.user),
        "is_creator": room.created_by_id == request.user.pk,
        "admin_ids": admin_ids,
    })


@login_required
@require_POST
def create_group(request):
    group_name = request.POST.get("group_name", "").strip()
    selected_ids = request.POST.getlist("participants")

    if not group_name or len(group_name) > 100:
        return redirect("home")

    if not selected_ids or len(selected_ids) != len(set(selected_ids)):
        return redirect("home")

    selected_users = User.objects.filter(
        pk__in=selected_ids,
        is_active=True,
    ).exclude(
        pk=request.user.pk,
    )

    # Reject the entire request if any submitted ID is invalid,
    # inactive, duplicated, or refers to the current user.
    if selected_users.count() != len(selected_ids):
        return redirect("home")

    with transaction.atomic():
        room = ChatRoom.objects.create(
            name=group_name,
            created_by=request.user,
        )
        room.participants.add(request.user, *selected_users)
        room.admins.add(request.user)

    return redirect("room", room_id=room.pk)


@login_required
@require_POST
def manage_group(request, room_id):
    # Lock the room row while applying a management action. Membership is
    # checked again on every request; hiding a button in HTML is not security.
    with transaction.atomic():
        room = get_object_or_404(
            ChatRoom.objects.select_for_update(),
            pk=room_id,
            participants=request.user,
        )

        action = request.POST.get("action", "")
        is_admin = room.is_admin(request.user)
        is_creator = room.created_by_id == request.user.pk

        if action == "rename":
            if not is_admin:
                return redirect("room", room_id=room.pk)

            new_name = request.POST.get("group_name", "").strip()
            if new_name and len(new_name) <= 100:
                room.name = new_name
                room.save(update_fields=["name"])

        elif action == "add":
            if not is_admin:
                return redirect("room", room_id=room.pk)

            user_id = request.POST.get("user_id", "")
            user = User.objects.filter(
                pk=user_id,
                is_active=True,
            ).first()

            if user and not room.participants.filter(pk=user.pk).exists():
                room.participants.add(user)

        elif action == "promote":
            if not is_admin:
                return redirect("room", room_id=room.pk)

            user_id = request.POST.get("user_id", "")
            target = room.participants.filter(pk=user_id).first()

            if target and not room.is_admin(target):
                room.admins.add(target)

        elif action == "transfer_ownership":
            # Only the current owner can transfer ownership, and only to
            # someone who is already both a participant and an admin.
            if not is_creator:
                return redirect("room", room_id=room.pk)

            user_id = request.POST.get("user_id", "")
            new_owner = room.participants.filter(pk=user_id).first()

            if (
                new_owner
                and new_owner.pk != request.user.pk
                and room.is_admin(new_owner)
            ):
                room.admins.add(request.user)
                room.admins.add(new_owner)
                room.created_by = new_owner
                room.save(update_fields=["created_by"])

        elif action == "remove":
            user_id = request.POST.get("user_id", "")
            target = room.participants.filter(pk=user_id).first()

            if not target:
                return redirect("room", room_id=room.pk)

            is_self_leave = target.pk == request.user.pk

            # A group owner must transfer ownership before leaving.
            if room.created_by_id == target.pk:
                return redirect("room", room_id=room.pk)

            # Members may leave themselves; removing another user is admin-only.
            if not is_self_leave and not is_admin:
                return redirect("room", room_id=room.pk)

            # Do not allow an empty room or a room without an administrator.
            if room.participants.count() <= 1:
                return redirect("room", room_id=room.pk)

            if room.is_admin(target) and room.admins.count() <= 1:
                return redirect("room", room_id=room.pk)

            room.admins.remove(target)
            room.participants.remove(target)

            if is_self_leave:
                return redirect("home")

        # Unknown actions are deliberately ignored.
        return redirect("room", room_id=room.pk)
