from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import Message


@receiver(post_save, sender=Message)
def broadcast_new_message(sender, instance, created, **kwargs):
    """Push newly-created chat messages out over the WebSocket group (FR-35),
    covering both user-sent messages and the SYSTEM: messages posted by the
    escrow views, so every code path that creates a Message stays real-time
    without having to remember to broadcast at each call site."""
    if not created:
        return

    from channels.layers import get_channel_layer
    from asgiref.sync import async_to_sync

    channel_layer = get_channel_layer()
    if channel_layer is None:
        return

    async_to_sync(channel_layer.group_send)(
        f'chat_{instance.problem_id}',
        {
            'type': 'chat_message',
            'message': {
                'id': instance.id,
                'sender_id': instance.sender_id,
                'sender_username': instance.sender.username,
                'content': instance.content,
                'attachment_url': instance.attachment.url if instance.attachment else None,
                'created_at': instance.created_at.isoformat(),
            },
        },
    )
