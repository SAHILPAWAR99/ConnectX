
import uuid
from datetime import timedelta

from asgiref.sync import async_to_sync
from channels.generic.websocket import JsonWebsocketConsumer
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from .models import (
    ChatRoom,
    Message,
    PresenceConnection,
    UserProfile,
)


HEARTBEAT_TIMEOUT = 90


class ChatConsumer(JsonWebsocketConsumer):

    # --------------------------------------------------
    # ACCESS CONTROL
    # --------------------------------------------------

    def is_current_member(self):
        user = self.scope.get("user")

        if not user or not user.is_authenticated or not user.is_active:
            return False

        return ChatRoom.objects.filter(
            id=self.room_id,
            participants=user,
        ).exists()

    def reject_if_not_member(self):
        if not self.is_current_member():
            self.close(code=4403)
            return True

        return False

    # --------------------------------------------------
    # STALE CONNECTION CLEANUP
    # --------------------------------------------------

    def cleanup_stale_connections(self):
        cutoff = timezone.now() - timedelta(seconds=HEARTBEAT_TIMEOUT)

        stale_connections = list(
            PresenceConnection.objects.filter(
                last_heartbeat__lt=cutoff
            ).select_related("user", "room")
        )

        if not stale_connections:
            return

        stale_ids = [connection.id for connection in stale_connections]
        affected_users = set()
        affected_user_rooms = set()

        for connection in stale_connections:
            affected_users.add(connection.user_id)

            affected_user_rooms.add((
                connection.user_id,
                connection.room_id,
                connection.user.username,
            ))

        PresenceConnection.objects.filter(id__in=stale_ids).delete()
        now = timezone.now()

        # Notify rooms where a user has no remaining connection.
        for user_id, room_id, username in affected_user_rooms:

            still_in_room = PresenceConnection.objects.filter(
                user_id=user_id,
                room_id=room_id,
            ).exists()

            if not still_in_room:
                async_to_sync(self.channel_layer.group_send)(
                    f"chat_{room_id}",
                    {
                        "type": "presence.update",
                        "username": username,
                        "online": False,
                        "last_seen": now.isoformat(),
                    },
                )

        # Update global last_seen when the user has no active connections.
        for user_id in affected_users:

            still_connected = PresenceConnection.objects.filter(
                user_id=user_id
            ).exists()

            if not still_connected:
                UserProfile.objects.update_or_create(
                    user_id=user_id,
                    defaults={"last_seen": now},
                )

    # --------------------------------------------------
    # CONNECT
    # --------------------------------------------------

    def connect(self):
        self.room_id = self.scope["url_route"]["kwargs"]["room_id"]
        self.room_group_name = f"chat_{self.room_id}"
        self.presence_registered = False

        user = self.scope.get("user")

        if not user or not user.is_authenticated or not user.is_active:
            self.close(code=4401)
            return

        self.username = user.username

        if not self.is_current_member():
            self.close(code=4403)
            return

        self.cleanup_stale_connections()

        # Register this connection safely.
        with transaction.atomic():

            User = get_user_model()
            User.objects.select_for_update().get(pk=user.pk)

            already_connected = PresenceConnection.objects.filter(
                user=user,
                room_id=self.room_id,
            ).exists()

            PresenceConnection.objects.create(
                user=user,
                room_id=self.room_id,
                channel_name=self.channel_name,
            )

            self.presence_registered = True

        async_to_sync(self.channel_layer.group_add)(
            self.room_group_name,
            self.channel_name,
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
            ).values_list("user__username", flat=True).distinct()
        )

        self.send_json({
            "type": "presence.snapshot",
            "online_users": online_users,
            "last_seen": last_seen_data,
        })

        if not already_connected:
            async_to_sync(self.channel_layer.group_send)(
                self.room_group_name,
                {
                    "type": "presence.update",
                    "username": self.username,
                    "online": True,
                    "last_seen": None,
                },
            )

    # --------------------------------------------------
    # DISCONNECT
    # --------------------------------------------------

    def disconnect(self, close_code):

        if hasattr(self, "room_group_name"):
            async_to_sync(self.channel_layer.group_discard)(
                self.room_group_name,
                self.channel_name,
            )

        if not getattr(self, "presence_registered", False):
            return

        PresenceConnection.objects.filter(
            channel_name=self.channel_name,
            user=self.scope["user"],
            room_id=self.room_id,
        ).delete()

        self.presence_registered = False
        last_seen = timezone.now()

        still_in_this_room = PresenceConnection.objects.filter(
            user=self.scope["user"],
            room_id=self.room_id,
        ).exists()

        if not still_in_this_room:
            async_to_sync(self.channel_layer.group_send)(
                self.room_group_name,
                {
                    "type": "presence.update",
                    "username": self.username,
                    "online": False,
                    "last_seen": last_seen.isoformat(),
                },
            )

        still_connected_anywhere = PresenceConnection.objects.filter(
            user=self.scope["user"]
        ).exists()

        if not still_connected_anywhere:
            UserProfile.objects.update_or_create(
                user=self.scope["user"],
                defaults={"last_seen": last_seen},
            )

    # --------------------------------------------------
    # RECEIVE JSON
    # --------------------------------------------------

    def receive_json(self, content, **kwargs):

        if not isinstance(content, dict):
            self.send_json({
                "type": "message.error",
                "error": "Invalid request format.",
            })
            return

        if self.reject_if_not_member():
            return

        event_type = content.get("type", "chat.message")

        # HEARTBEAT
        if event_type == "heartbeat":

            updated = PresenceConnection.objects.filter(
                channel_name=self.channel_name,
                user=self.scope["user"],
                room_id=self.room_id,
            ).update(last_heartbeat=timezone.now())

            if updated:
                self.send_json({"type": "heartbeat.ack"})

            return

        # TYPING
        if event_type == "typing":

            async_to_sync(self.channel_layer.group_send)(
                self.room_group_name,
                {
                    "type": "chat.typing",
                    "username": self.username,
                    "is_typing": bool(content.get("is_typing", False)),
                },
            )

            return

        # MESSAGES
        if event_type != "chat.message":
            return

        raw_message = content.get("message", "")

        if not isinstance(raw_message, str):
            self.send_json({
                "type": "message.error",
                "error": "Message must be text.",
            })
            return

        message = raw_message.strip()
        client_id = content.get("client_id")

        if not message or len(message) > 2000:
            self.send_json({
                "type": "message.error",
                "client_id": (
                    str(client_id)
                    if client_id is not None else None
                ),
                "error": "Message must contain between 1 and 2000 characters.",
            })
            return

        try:
            client_id = uuid.UUID(str(client_id))

        except (ValueError, TypeError, AttributeError):
            self.send_json({
                "type": "message.error",
                "client_id": (
                    str(client_id)
                    if client_id is not None else None
                ),
                "error": "Invalid message ID.",
            })
            return

        # Re-check membership immediately before writing.
        if self.reject_if_not_member():
            return

        saved_message, created = Message.objects.get_or_create(
            client_id=client_id,
            defaults={
                "room_id": self.room_id,
                "sender": self.scope["user"],
                "content": message,
            },
        )

        # A client ID cannot be reused for another room or sender.
        if (
            saved_message.room_id != self.room_id
            or saved_message.sender_id != self.scope["user"].id
        ):
            self.send_json({
                "type": "message.error",
                "client_id": str(client_id),
                "error": "Message ID conflict.",
            })
            return

        self.send_json({
            "type": "message.ack",
            "client_id": str(client_id),
            "message_id": saved_message.id,
            "timestamp": saved_message.timestamp.isoformat(),
        })

        if created:
            async_to_sync(self.channel_layer.group_send)(
                self.room_group_name,
                {
                    "type": "chat.message",
                    "message": saved_message.content,
                    "username": saved_message.sender.username,
                    "timestamp": saved_message.timestamp.isoformat(),
                    "message_id": saved_message.id,
                    "client_id": str(client_id),
                },
            )

    # --------------------------------------------------
    # MESSAGE BROADCAST
    # --------------------------------------------------

    def chat_message(self, event):

        if self.reject_if_not_member():
            return

        self.send_json({
            "type": "chat.message",
            "message": event["message"],
            "username": event["username"],
            "timestamp": event["timestamp"],
            "message_id": event["message_id"],
            "client_id": event["client_id"],
        })

    # --------------------------------------------------
    # PRESENCE BROADCAST
    # --------------------------------------------------

    def presence_update(self, event):

        if self.reject_if_not_member():
            return

        self.send_json({
            "type": "presence.update",
            "username": event["username"],
            "online": event["online"],
            "last_seen": event.get("last_seen"),
        })

    # --------------------------------------------------
    # TYPING BROADCAST
    # --------------------------------------------------

    def chat_typing(self, event):

        if self.reject_if_not_member():
            return

        if event["username"] == self.username:
            return

        self.send_json({
            "type": "typing",
            "username": event["username"],
            "is_typing": event["is_typing"],
        })

    # --------------------------------------------------
    # DAY 11 - ATTACHMENT BROADCAST
    # --------------------------------------------------

    def chat_attachment(self, event):

        if self.reject_if_not_member():
            return

        self.send_json({
            "type": "chat.attachment",
            "message_id": event["message_id"],
            "client_id": event["client_id"],
            "username": event["username"],
            "message": event["message"],
            "timestamp": event["timestamp"],
            "attachment_name": event["attachment_name"],
            "attachment_type": event["attachment_type"],
            "attachment_url": event["attachment_url"],
            "is_image": event["is_image"],
        })
