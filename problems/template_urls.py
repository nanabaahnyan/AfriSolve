from django.urls import path
from .views import (
    problem_list_view, problem_detail_view,
    problem_chat_view, problem_post_view,
    progress_create_view, escrow_agreement_pdf_view,
)
from .admin_views import (
    problem_admin_list_view,
    problem_admin_create_view,
    problem_admin_update_view,
    problem_admin_delete_view,
)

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

    path('<int:pk>/', problem_detail_view, name='detail'),
    path('<int:pk>/chat/', problem_chat_view, name='chat'),
    path('post/', problem_post_view, name='post'),
    path('progress/create/', progress_create_view, name='progress_create'),
    path('escrow/<int:escrow_id>/agreement.pdf', escrow_agreement_pdf_view, name='escrow_agreement_pdf'),
]
