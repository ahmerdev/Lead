"""Live chat between a website visitor and the agency owner (plain HTTP polling: works on cPanel, no websockets)."""
import uuid

from django.db import models

from apps.accounts.models import Workspace
from apps.leads.models import Lead

MAX_MESSAGE = 1000


class ChatSession(models.Model):
    STATUS_CHOICES = (('OPEN', 'Open'), ('CLOSED', 'Closed'))

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='chat_sessions')
    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    visitor_name = models.CharField(max_length=120, blank=True)
    visitor_email = models.EmailField(blank=True)
    lead = models.ForeignKey(Lead, null=True, blank=True, on_delete=models.SET_NULL, related_name='chat_sessions')
    status = models.CharField(max_length=8, choices=STATUS_CHOICES, default='OPEN', db_index=True)
    page = models.CharField(max_length=200, blank=True)
    ip_hash = models.CharField(max_length=64, blank=True)
    unread_owner = models.PositiveIntegerField(default=0, help_text='Visitor messages the owner has not seen yet')
    owner_notified = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    last_message_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-last_message_at']

    def __str__(self):
        return f'{self.display_name} ({self.status})'

    @property
    def display_name(self):
        return self.visitor_name or self.visitor_email or f'Visitor {str(self.token)[:4]}'


class ChatMessage(models.Model):
    SENDER_CHOICES = (('VISITOR', 'Visitor'), ('OWNER', 'You'))

    session = models.ForeignKey(ChatSession, on_delete=models.CASCADE, related_name='messages')
    sender = models.CharField(max_length=8, choices=SENDER_CHOICES)
    text = models.CharField(max_length=MAX_MESSAGE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return f'{self.sender}: {self.text[:40]}'
