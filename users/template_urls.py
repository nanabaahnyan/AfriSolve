from django.urls import path
from .views import (
    user_detail_view,
    verify_email_view,
    resend_verification_view,
    complete_dashboard_tour_view,
)
from .admin_views import (
    user_admin_list_view,
    user_admin_create_view,
    user_admin_update_view,
    user_admin_delete_view,
)

urlpatterns = [
    # Email verification (item 6, replaces Ghana Card admin verification)
    path('verify-email/<str:token>/', verify_email_view, name='verify_email'),
    path('resend-verification/', resend_verification_view, name='resend_verification'),

    # Dashboard onboarding tour
    path('tour/complete/', complete_dashboard_tour_view, name='complete_dashboard_tour'),

    # Admin CRUD (item 1)
    path('admin/', user_admin_list_view, name='user_admin_list'),
    path('admin/create/', user_admin_create_view, name='user_admin_create'),
    path('admin/<int:pk>/edit/', user_admin_update_view, name='user_admin_update'),
    path('admin/<int:pk>/delete/', user_admin_delete_view, name='user_admin_delete'),

    path('<int:pk>/', user_detail_view, name='user_profile_detail'),
]
