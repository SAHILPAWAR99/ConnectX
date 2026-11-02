from django.contrib import admin
from .models import UserProfile, ChatRoom, Message

admin.site.register(UserProfile)
admin.site.register(ChatRoom)
admin.site.register(Message)