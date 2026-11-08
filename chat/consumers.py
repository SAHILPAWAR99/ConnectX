
from channels.generic.websocket import JsonWebsocketConsumer
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.db import transaction

from .models import ChatRoom, Message, PresenceConnection


class ChatConsumer(JsonWebsocketConsumer):

    def connect(self):
        self.room_id = self.scope["url_route"]["kwargs"]["room_id"]
        self.room_group_name = f"chat_{self.room_id}"
        self.presence_registered = False
        self.username = self.scope["user"].username

        user = self.scope["user"]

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

        # Register this connection and detect first connection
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

        # Send current online users to this connection
        online_users = list(
            PresenceConnection.objects.filter(
                room_id=self.room_id
            ).values_list("user__username", flat=True).distinct()
        )

        self.send_json({
            "type": "presence.snapshot",
            "online_users": online_users
        })

        # Notify others only when this is the user's first connection
        if not already_connected:
            async_to_sync(self.channel_layer.group_send)(
                self.room_group_name,
                {
                    "type": "presence.update",
                    "username": self.username,
                    "online": True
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

            # Check whether another tab is still connected
            still_connected = PresenceConnection.objects.filter(
                user=self.scope["user"],
                room_id=self.room_id
            ).exists()

            if not still_connected:
                async_to_sync(self.channel_layer.group_send)(
                    self.room_group_name,
                    {
                        "type": "presence.update",
                        "username": self.username,
                        "online": False
                    }
                )

    def receive_json(self, content, **kwargs):

        message = content.get("message", "").strip()

        if not message or len(message) > 2000:
            return

        saved_message = Message.objects.create(
            room_id=self.room_id,
            sender=self.scope["user"],
            content=message
        )

        async_to_sync(self.channel_layer.group_send)(
            self.room_group_name,
            {
                "type": "chat.message",
                "message": saved_message.content,
                "username": saved_message.sender.username,
                "timestamp": saved_message.timestamp.isoformat(),
                "message_id": saved_message.id,
            }
        )

    def chat_message(self, event):

        self.send_json({
            "type": "chat.message",
            "message": event["message"],
            "username": event["username"],
            "timestamp": event["timestamp"],
            "message_id": event["message_id"],
        })

    def presence_update(self, event):

        self.send_json({
            "type": "presence.update",
            "username": event["username"],
            "online": event["online"]
        })
