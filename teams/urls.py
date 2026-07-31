from django.urls import path
from .views import (
    TeamListCreateView,
    TeamDetailView,
    TeamInvitationResponseView,
    MyInvitationsView,
)

urlpatterns = [
    path('', TeamListCreateView.as_view(), name='team_list_create'),
    path('<int:pk>/', TeamDetailView.as_view(), name='team_detail'),
    path('invitations/mine/', MyInvitationsView.as_view(), name='my_invitations'),
    path('invitations/<int:pk>/respond/', TeamInvitationResponseView.as_view(), name='invitation_respond'),
]
