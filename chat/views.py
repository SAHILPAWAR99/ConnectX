
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login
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

    rooms = ChatRoom.objects.filter(
        participants=request.user
    ).order_by("-created_at")

    return render(request, "chat/home.html", {
        "rooms": rooms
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
