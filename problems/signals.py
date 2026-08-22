from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import Message


# Pushes every newly-created Message (user or SYSTEM:) over its WebSocket group so no call site has to remember to broadcast manually.
@receiver(post_save, sender=Message)
def broadcast_new_message(sender, instance, created, **kwargs):
    if not created:
        return

    from channels.layers import get_channel_layer
    from asgiref.sync import async_to_sync

    channel_layer = get_channel_layer()
    if channel_layer is None:
        return

    try:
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
    except Exception:
        # Broker hiccup must never 500 the save — message is already persisted, only the live push is skipped.
        import logging
        logging.getLogger(__name__).warning(
            "Could not broadcast chat message %s over WebSocket (channel layer unavailable).",
            instance.id,
        )
