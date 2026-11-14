
import uuid

from django.db import models
from django.conf import settings
from django.utils import timezone


class UserProfile(models.Model):

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE
    )

    bio = models.TextField(blank=True)

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    last_seen = models.DateTimeField(
        null=True,
        blank=True
    )

    def __str__(self):
        return self.user.username


class ChatRoom(models.Model):

    name = models.CharField(
        max_length=100,
        blank=True
    )

    participants = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name="chat_rooms"
    )

    # Original creator of the group
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_chat_rooms"
    )

    # Users who have admin privileges
    admins = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="admin_chat_rooms"
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    def is_admin(self, user):
        return self.admins.filter(pk=user.pk).exists()

    def is_participant(self, user):
        return self.participants.filter(pk=user.pk).exists()

    def __str__(self):
        return self.name or f"Chat Room {self.id}"


class Message(models.Model):

    room = models.ForeignKey(
        ChatRoom,
        on_delete=models.CASCADE,
        related_name="messages"
    )

    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE
    )

    content = models.TextField()

    timestamp = models.DateTimeField(
        auto_now_add=True
    )

    client_id = models.UUIDField(
        default=uuid.uuid4,
        editable=False,
        unique=True
    )

    class Meta:
        ordering = ["timestamp"]

    def __str__(self):
        return f"{self.sender} : {self.content[:30]}"


class PresenceConnection(models.Model):

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="presence_connections"
    )

    room = models.ForeignKey(
        ChatRoom,
        on_delete=models.CASCADE,
        related_name="presence_connections"
    )

    channel_name = models.CharField(
        max_length=255,
        unique=True
    )

    connected_at = models.DateTimeField(
        auto_now_add=True
    )

    last_heartbeat = models.DateTimeField(
        default=timezone.now,
        db_index=True
    )

    def __str__(self):
        return f"{self.user.username} in room {self.room_id}"
