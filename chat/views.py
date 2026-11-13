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

    return render(request, "chat/room.html", {
        "room": room,
        "messages": messages,
        "participants": participants,
        "member_count": participants.count()
    })


@login_required
@require_POST
def create_group(request):
    group_name = request.POST.get("group_name", "").strip()

    selected_ids = request.POST.getlist("participants")

    if not group_name:
        return redirect("home")

    if len(group_name) > 100:
        return redirect("home")

    if not selected_ids:
        return redirect("home")

    selected_users = User.objects.filter(
        id__in=selected_ids,
        is_active=True
    ).exclude(
        id=request.user.id
    )

    if selected_users.count() != len(set(selected_ids)):
        return redirect("home")

    if not selected_users.exists():
        return redirect("home")

    room = ChatRoom.objects.create(
        name=group_name
    )

    room.participants.add(request.user)
    room.participants.add(*selected_users)

    return redirect("room", room_id=room.id)