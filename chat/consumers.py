
from channels.generic.websocket import JsonWebsocketConsumer
from asgiref.sync import async_to_sync

from .models import ChatRoom, Message


class ChatConsumer(JsonWebsocketConsumer):

    def connect(self):
        self.room_id = self.scope["url_route"]["kwargs"]["room_id"]
        self.room_group_name = f"chat_{self.room_id}"

        user = self.scope["user"]

        # Only authenticated room participants can connect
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

        async_to_sync(self.channel_layer.group_add)(
            self.room_group_name,
            self.channel_name
        )

        self.accept()

    def disconnect(self, close_code):
        if hasattr(self, "room_group_name"):
            async_to_sync(self.channel_layer.group_discard)(
                self.room_group_name,
                self.channel_name
            )

    def receive_json(self, content, **kwargs):
        message = content.get("message", "").strip()

        if not message or len(message) > 2000:
            return

        # Save message in the database
        saved_message = Message.objects.create(
            room_id=self.room_id,
            sender=self.scope["user"],
            content=message
        )

        # Broadcast the saved message to everyone in the room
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
            "message": event["message"],
            "username": event["username"],
            "timestamp": event["timestamp"],
            "message_id": event["message_id"],
        })
