from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied
from .models import Notification
from .serializers import NotificationSerializer

class NotificationListCreateView(generics.ListCreateAPIView):
    """Personal notification feed (used by base.html's bell-badge poller).

    Always scoped to the requesting user — an earlier is_staff bypass
    returned every user's notifications to any admin/staff account here,
    which is what caused admins to see "random" notifications that weren't
    theirs. The separate admin "Manage Notifications" tool
    (notification_list_view below) is a distinct SSR feature with its own
    explicit all-notifications view; it doesn't use this API, so there's no
    legitimate reason for this endpoint to ever return anyone else's
    notifications.
    """
    serializer_class = NotificationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Notification.objects.filter(user=self.request.user).order_by('-created_at')

    def perform_create(self, serializer):
        if not self.request.user.is_staff:
            raise PermissionDenied("Only admins can manually create notifications.")
        serializer.save()

class NotificationDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = NotificationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Notification.objects.filter(user=self.request.user)

    def perform_destroy(self, instance):
        if not self.request.user.is_staff:
            raise PermissionDenied("Only admins can delete notifications.")
        instance.delete()


# ==========================================
# Native Django Template / SSR Frontend Views
# ==========================================
from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages as django_messages

from users.models import CustomUser


@login_required
def notification_list_view(request):
    is_admin = request.user.role == 'admin' or request.user.is_staff

    if request.method == 'POST' and is_admin:
        action = request.POST.get('action')

        if action == 'create':
            target_users = list(CustomUser.objects.filter(pk__in=request.POST.getlist('user_ids')))
            message = request.POST.get('message', '').strip()
            if target_users and message:
                Notification.objects.bulk_create([
                    Notification(user=u, message=message) for u in target_users
                ])
                if len(target_users) == 1:
                    django_messages.success(request, f"Notification sent to {target_users[0].username}.")
                else:
                    django_messages.success(request, f"Notification sent to {len(target_users)} recipients.")
            else:
                django_messages.error(request, "Select at least one recipient and enter a message.")

        elif action == 'update':
            notification = Notification.objects.filter(pk=request.POST.get('notification_id')).first()
            if notification:
                message = request.POST.get('message', '').strip()
                if message:
                    notification.message = message
                notification.is_read = request.POST.get('is_read') == 'on'
                notification.save()
                django_messages.success(request, "Notification updated.")

        elif action == 'delete':
            deleted, _ = Notification.objects.filter(pk=request.POST.get('notification_id')).delete()
            if deleted:
                django_messages.success(request, "Notification deleted.")

        elif action == 'bulk_delete':
            ids = request.POST.getlist('notification_ids')
            deleted, _ = Notification.objects.filter(pk__in=ids).delete()
            if deleted:
                django_messages.success(request, f"{deleted} notification{'s' if deleted != 1 else ''} deleted.")
            else:
                django_messages.error(request, "Select at least one notification to delete.")

        return redirect('notifications:list')

    notifications = Notification.objects.filter(user=request.user).order_by('-created_at')

    # Mark all as read when user visits this page
    Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)

    context = {'notifications': notifications}

    if is_admin:
        context['all_notifications'] = Notification.objects.select_related('user').order_by('-created_at')
        context['all_users'] = CustomUser.objects.order_by('username')

    return render(request, 'notifications/list.html', context)
