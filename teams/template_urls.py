from django.urls import path
from .views import (
    team_detail_view, team_create_view,
    team_invite_accept_view, team_invite_decline_view,
)

app_name = 'teams'

urlpatterns = [
    path('create/', team_create_view, name='create'),
    path('invites/<str:token>/accept/', team_invite_accept_view, name='invite_accept'),
    path('invites/<str:token>/decline/', team_invite_decline_view, name='invite_decline'),
    path('<int:pk>/', team_detail_view, name='detail'),
]
