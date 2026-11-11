
import uuid

from channels.generic.websocket import JsonWebsocketConsumer
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from .models import (
    ChatRoom,
    Message,
    PresenceConnection,
    UserProfile
)


class ChatConsumer(JsonWebsocketConsumer):

    def connect(self):
        self.room_id = self.scope["url_route"]["kwargs"]["room_id"]
        self.room_group_name = f"chat_{self.room_id}"
        self.presence_registered = False

        user = self.scope["user"]
        self.username = user.username

        if not user.is_authenticated:
            self.close()
            return

        room_exists = ChatRoom.objects.filter(
            id=self.room_id,
            participants=user
        ).exists()

        if not room_exists:
            self.close()
            return

        with transaction.atomic():
            User = get_user_model()
            User.objects.select_for_update().get(pk=user.pk)

            already_connected = PresenceConnection.objects.filter(
                user=user,
                room_id=self.room_id
            ).exists()

            PresenceConnection.objects.create(
                user=user,
                room_id=self.room_id,
                channel_name=self.channel_name
            )

            self.presence_registered = True

        async_to_sync(self.channel_layer.group_add)(
            self.room_group_name,
            self.channel_name
        )

        self.accept()

        participants = ChatRoom.objects.get(
            id=self.room_id
        ).participants.all()

        profiles = UserProfile.objects.filter(
            user__in=participants
        ).select_related("user")

        last_seen_data = {
            profile.user.username: (
                profile.last_seen.isoformat()
                if profile.last_seen else None
            )
            for profile in profiles
        }

        online_users = list(
            PresenceConnection.objects.filter(
                room_id=self.room_id
            ).values_list(
                "user__username",
                flat=True
            ).distinct()
        )

        self.send_json({
            "type": "presence.snapshot",
            "online_users": online_users,
            "last_seen": last_seen_data
        })

        if not already_connected:
            async_to_sync(self.channel_layer.group_send)(
                self.room_group_name,
                {
                    "type": "presence.update",
                    "username": self.username,
                    "online": True,
                    "last_seen": None
                }
            )

    def disconnect(self, close_code):

        if hasattr(self, "room_group_name"):
            async_to_sync(self.channel_layer.group_discard)(
                self.room_group_name,
                self.channel_name
            )

        if getattr(self, "presence_registered", False):

            PresenceConnection.objects.filter(
                channel_name=self.channel_name
            ).delete()

            self.presence_registered = False

            still_connected = PresenceConnection.objects.filter(
                user=self.scope["user"]
            ).exists()

            if not still_connected:

                last_seen = timezone.now()

                UserProfile.objects.update_or_create(
                    user=self.scope["user"],
                    defaults={"last_seen": last_seen}
                )

                async_to_sync(self.channel_layer.group_send)(
                    self.room_group_name,
                    {
                        "type": "presence.update",
                        "username": self.username,
                        "online": False,
                        "last_seen": last_seen.isoformat()
                    }
                )

    def receive_json(self, content, **kwargs):

        event_type = content.get("type", "chat.message")

        # Typing events
        if event_type == "typing":

            async_to_sync(self.channel_layer.group_send)(
                self.room_group_name,
                {
                    "type": "chat.typing",
                    "username": self.username,
                    "is_typing": bool(content.get("is_typing", False))
                }
            )

            return

        # Normal messages
        if event_type != "chat.message":
            return

        message = content.get("message", "").strip()
        client_id = content.get("client_id")

        if not message or len(message) > 2000:
            return

        # Validate client-generated UUID
        try:
            client_id = uuid.UUID(str(client_id))
        except (ValueError, TypeError, AttributeError):
            self.send_json({
                "type": "message.error",
                "client_id": str(client_id),
                "error": "Invalid message ID."
            })
            return

        # Find or create message safely
        saved_message, created = Message.objects.get_or_create(
            client_id=client_id,
            defaults={
                "room_id": self.room_id,
                "sender": self.scope["user"],
                "content": message
            }
        )

        # Prevent reusing another user's message ID
        if (
            saved_message.room_id != self.room_id
            or saved_message.sender_id != self.scope["user"].id
        ):
            self.send_json({
                "type": "message.error",
                "client_id": str(client_id),
                "error": "Message ID conflict."
            })
            return

        # Confirm successful database storage to sender
        self.send_json({
            "type": "message.ack",
            "client_id": str(client_id),
            "message_id": saved_message.id,
            "timestamp": saved_message.timestamp.isoformat()
        })

        # Broadcast only newly created messages
        if created:
            async_to_sync(self.channel_layer.group_send)(
                self.room_group_name,
                {
                    "type": "chat.message",
                    "message": saved_message.content,
                    "username": saved_message.sender.username,
                    "timestamp": saved_message.timestamp.isoformat(),
                    "message_id": saved_message.id,
                    "client_id": str(client_id)
                }
            )

    def chat_message(self, event):

        self.send_json({
            "type": "chat.message",
            "message": event["message"],
            "username": event["username"],
            "timestamp": event["timestamp"],
            "message_id": event["message_id"],
            "client_id": event["client_id"]
        })

    def presence_update(self, event):

        self.send_json({
            "type": "presence.update",
            "username": event["username"],
            "online": event["online"],
            "last_seen": event.get("last_seen")
        })

    def chat_typing(self, event):

        if event["username"] == self.username:
            return

        self.send_json({
            "type": "typing",
            "username": event["username"],
            "is_typing": event["is_typing"]
        })
