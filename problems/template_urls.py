from django.urls import path
from .views import (
    problem_list_view, problem_detail_view,
    problem_chat_view, problem_post_view,
    progress_create_view, escrow_agreement_pdf_view,
    milestones_view, milestone_submit_view, milestone_confirm_view,
)
from .admin_views import (
    problem_admin_list_view,
    problem_admin_create_view,
    problem_admin_update_view,
    problem_admin_delete_view,
    problem_milestones_admin_view,
    github_sync_status_view,
    github_sync_retry_view,
    escrow_admin_list_view,
)
from .analytics_views import dashboard_analytics_view

app_name = 'problems'

urlpatterns = [
    path('', problem_list_view, name='list'),

    # Admin CRUD (item 1) — must precede '<int:pk>/' only where it'd otherwise
    # collide; 'admin/' isn't a valid int so ordering doesn't strictly matter,
    # kept first for readability.
    path('admin/', problem_admin_list_view, name='problem_admin_list'),
    path('admin/create/', problem_admin_create_view, name='problem_admin_create'),
    path('admin/<int:pk>/edit/', problem_admin_update_view, name='problem_admin_update'),
    path('admin/<int:pk>/delete/', problem_admin_delete_view, name='problem_admin_delete'),
    path('admin/<int:pk>/milestones/', problem_milestones_admin_view, name='problem_milestones_admin'),
    path('admin/github-sync/', github_sync_status_view, name='github_sync_status'),
    path('admin/github-sync/<int:milestone_id>/retry/', github_sync_retry_view, name='github_sync_retry'),
    path('admin/analytics/', dashboard_analytics_view, name='dashboard_analytics'),
    path('admin/escrows/', escrow_admin_list_view, name='escrow_admin_list'),

    path('<int:pk>/', problem_detail_view, name='detail'),
    path('<int:pk>/chat/', problem_chat_view, name='chat'),
    path('<int:pk>/milestones/', milestones_view, name='milestones'),
    path('<int:pk>/milestones/submit/', milestone_submit_view, name='milestone_submit'),
    path('<int:pk>/milestones/confirm/', milestone_confirm_view, name='milestone_confirm'),
    path('post/', problem_post_view, name='post'),
    path('progress/create/', progress_create_view, name='progress_create'),
    path('escrow/<int:escrow_id>/agreement.pdf', escrow_agreement_pdf_view, name='escrow_agreement_pdf'),
]
