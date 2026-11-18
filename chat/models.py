
import uuid
from pathlib import PurePath

from django.db import models
from django.conf import settings
from django.utils import timezone
from django.core.validators import FileExtensionValidator
from django.core.exceptions import ValidationError


# ==========================================
# ATTACHMENT SETTINGS
# ==========================================

MAX_ATTACHMENT_SIZE = 10 * 1024 * 1024  # 10 MB

ALLOWED_ATTACHMENT_EXTENSIONS = [
    "png",
    "jpg",
    "jpeg",
    "gif",
    "webp",
    "pdf",
    "txt",
    "docx",
    "xlsx",
    "pptx",
    "csv",
    "zip",
]


def validate_attachment_size(file):
    if file.size > MAX_ATTACHMENT_SIZE:
        raise ValidationError("File size cannot exceed 10 MB.")


# ==========================================
# USER PROFILE
# ==========================================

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


# ==========================================
# CHAT ROOM
# ==========================================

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


# ==========================================
# MESSAGE
# ==========================================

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

    content = models.TextField(blank=True)

    # File or image attachment
    attachment = models.FileField(
        upload_to="chat_attachments/%Y/%m/",
        blank=True,
        null=True,
        validators=[
            FileExtensionValidator(
                allowed_extensions=ALLOWED_ATTACHMENT_EXTENSIONS
            ),
            validate_attachment_size,
        ],
    )

    attachment_name = models.CharField(
        max_length=255,
        blank=True
    )

    attachment_type = models.CharField(
        max_length=100,
        blank=True
    )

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
        preview = self.content[:30] if self.content else "Attachment"
        return f"{self.sender} : {preview}"

    @property
    def has_attachment(self):
        return bool(self.attachment)

    @property
    def is_image(self):
        if not self.attachment_name:
            return False

        extension = PurePath(self.attachment_name).suffix.lower()

        return extension in {
            ".png",
            ".jpg",
            ".jpeg",
            ".gif",
            ".webp",
        }


# ==========================================
# ONLINE PRESENCE
# ==========================================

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
