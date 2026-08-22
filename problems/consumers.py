import json

from channels.generic.websocket import AsyncWebsocketConsumer
from channels.db import database_sync_to_async

from .authz import is_authorized_for_chat


# Per-problem real-time chat (FR-35); one channel group per problem, only poster/assigned developer/team/admins may join.
class ChatConsumer(AsyncWebsocketConsumer):

    async def connect(self):
        self.problem_id = self.scope['url_route']['kwargs']['problem_id']
        self.group_name = f'chat_{self.problem_id}'
        user = self.scope.get('user')

        allowed = await self._user_can_access(user)
        if not allowed:
            await self.close()
            return

        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        if hasattr(self, 'group_name'):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    # Messages are created via the REST endpoint (shared validation); this socket only broadcasts that one exists.
    async def receive(self, text_data):
        pass

    async def chat_message(self, event):
        await self.send(text_data=json.dumps(event['message']))

    @database_sync_to_async
    def _user_can_access(self, user):
        if not user or not user.is_authenticated:
            return False
        from .models import Problem
        try:
            problem = Problem.objects.select_related('poster', 'assigned_developer').get(id=self.problem_id)
        except Problem.DoesNotExist:
            return False
        return is_authorized_for_chat(problem, user)
