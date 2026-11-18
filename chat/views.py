
import os
import mimetypes

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, get_user_model
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.db import transaction
from django.http import JsonResponse
from django.core.exceptions import ValidationError

from .forms import RegisterForm
from .models import (
    ChatRoom,
    Message,
    MAX_ATTACHMENT_SIZE,
    validate_attachment_size,
    ALLOWED_ATTACHMENT_EXTENSIONS,
)


User = get_user_model()


# ==========================================
# REGISTRATION
# ==========================================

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


# ==========================================
# HOME
# ==========================================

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


# ==========================================
# CHAT ROOM
# ==========================================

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


# ==========================================
# DAY 11 - ATTACHMENT UPLOAD
# ==========================================

@login_required
@require_POST
def upload_attachment(request, room_id):

    if not request.user.is_active:
        return JsonResponse({
            "error": "Your account is inactive."
        }, status=403)

    room = get_object_or_404(
        ChatRoom,
        pk=room_id,
        participants=request.user,
    )

    uploaded_file = request.FILES.get("attachment")
    message_content = request.POST.get("message", "").strip()

    if len(message_content) > 2000:
        return JsonResponse({
            "error": "Message cannot exceed 2000 characters."
        }, status=400)

    if not uploaded_file and not message_content:
        return JsonResponse({
            "error": "Please provide a message or attachment."
        }, status=400)

    attachment_name = ""
    attachment_type = ""

    if uploaded_file:

        original_name = (uploaded_file.name or "").replace("\\", "/")
        attachment_name = os.path.basename(original_name).strip()

        if not attachment_name or len(attachment_name) > 255:
            return JsonResponse({
                "error": "Invalid filename."
            }, status=400)

        extension = os.path.splitext(
            attachment_name
        )[1].lower().lstrip(".")

        if extension not in ALLOWED_ATTACHMENT_EXTENSIONS:
            return JsonResponse({
                "error": "This file type is not allowed."
            }, status=400)

        if uploaded_file.size > MAX_ATTACHMENT_SIZE:
            return JsonResponse({
                "error": "File size cannot exceed 10 MB."
            }, status=400)

        try:
            attachment_field = Message._meta.get_field("attachment")
            attachment_field.run_validators(uploaded_file)
            validate_attachment_size(uploaded_file)

        except ValidationError as error:
            return JsonResponse({
                "error": str(error.messages[0])
            }, status=400)

        attachment_type = (
            mimetypes.guess_type(attachment_name)[0]
            or "application/octet-stream"
        )

    try:
        with transaction.atomic():

            # Check membership again immediately before saving.
            if not ChatRoom.objects.filter(
                pk=room.pk,
                participants=request.user,
            ).exists():
                return JsonResponse({
                    "error": "You are no longer a member of this room."
                }, status=403)

            message = Message(
                room=room,
                sender=request.user,
                content=message_content,
                attachment=uploaded_file,
                attachment_name=attachment_name,
                attachment_type=attachment_type,
            )

            message.full_clean()
            message.save()

    except ValidationError as error:
        return JsonResponse({
            "error": str(error)
        }, status=400)

    except Exception:
        return JsonResponse({
            "error": "Unable to upload attachment. Please try again."
        }, status=500)

    # ======================================
    # REAL-TIME ATTACHMENT BROADCAST
    # ======================================

    channel_layer = get_channel_layer()

    if channel_layer:
        async_to_sync(channel_layer.group_send)(
            f"chat_{room.pk}",
            {
                "type": "chat.attachment",
                "message_id": message.id,
                "client_id": str(message.client_id),
                "username": request.user.username,
                "message": message.content,
                "timestamp": message.timestamp.isoformat(),
                "attachment_name": message.attachment_name,
                "attachment_type": message.attachment_type,
                "attachment_url": (
                    message.attachment.url
                    if message.has_attachment else None
                ),
                "is_image": message.is_image,
            }
        )

    return JsonResponse({
        "success": True,
        "message_id": message.id,
        "client_id": str(message.client_id),
        "username": request.user.username,
        "message": message.content,
        "timestamp": message.timestamp.isoformat(),
        "has_attachment": message.has_attachment,
        "attachment_name": message.attachment_name,
        "attachment_type": message.attachment_type,
        "attachment_url": (
            request.build_absolute_uri(message.attachment.url)
            if message.has_attachment else None
        ),
        "is_image": message.is_image,
    })


# ==========================================
# GROUP CREATION
# ==========================================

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


# ==========================================
# GROUP MANAGEMENT
# ==========================================

@login_required
@require_POST
def manage_group(request, room_id):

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

            if room.created_by_id == target.pk:
                return redirect("room", room_id=room.pk)

            if not is_self_leave and not is_admin:
                return redirect("room", room_id=room.pk)

            if room.participants.count() <= 1:
                return redirect("room", room_id=room.pk)

            if room.is_admin(target) and room.admins.count() <= 1:
                return redirect("room", room_id=room.pk)

            room.admins.remove(target)
            room.participants.remove(target)

            if is_self_leave:
                return redirect("home")

        return redirect("room", room_id=room.pk)
