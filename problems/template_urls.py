from django.urls import path
from .views import (
    problem_list_view, problem_detail_view,
    problem_chat_view, problem_post_view,
    escrow_agreement_pdf_view,
    milestones_view, milestone_submit_view, milestone_confirm_view,
    milestone_propose_view, milestone_reject_view,
    poster_funding_list_view, poster_pending_milestones_view,
    poster_pending_proposals_view, payment_history_view,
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
    proposals_admin_list_view,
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
    path('admin/proposals/', proposals_admin_list_view, name='proposals_admin_list'),

    # Poster self-service pages (must precede '<int:pk>/' — none of these
    # slugs are numeric so there's no actual collision, but kept above it
    # for readability alongside the admin block).
    path('my-funding/', poster_funding_list_view, name='poster_funding_list'),
    path('my-milestones/', poster_pending_milestones_view, name='poster_pending_milestones'),
    path('my-proposals/', poster_pending_proposals_view, name='poster_pending_proposals'),
    path('payment-history/', payment_history_view, name='payment_history'),

    path('<int:pk>/', problem_detail_view, name='detail'),
    path('<int:pk>/chat/', problem_chat_view, name='chat'),
    path('<int:pk>/milestones/', milestones_view, name='milestones'),
    path('<int:pk>/milestones/propose/', milestone_propose_view, name='milestone_propose'),
    path('<int:pk>/milestones/submit/', milestone_submit_view, name='milestone_submit'),
    path('<int:pk>/milestones/confirm/', milestone_confirm_view, name='milestone_confirm'),
    path('<int:pk>/milestones/reject/', milestone_reject_view, name='milestone_reject'),
    path('post/', problem_post_view, name='post'),
    path('escrow/<int:escrow_id>/agreement.pdf', escrow_agreement_pdf_view, name='escrow_agreement_pdf'),
]
