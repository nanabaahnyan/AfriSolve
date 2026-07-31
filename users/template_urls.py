from django.urls import path
from .views import (
    user_detail_view,
    verification_queue_view,
    verification_review_view,
    verification_decide_view,
    ghana_card_image_view,
)
from .admin_views import (
    user_admin_list_view,
    user_admin_create_view,
    user_admin_update_view,
    user_admin_delete_view,
)

urlpatterns = [
    path('verification/', verification_queue_view, name='verification_queue'),
    path('verification/<int:pk>/review/', verification_review_view, name='verification_review'),
    path('verification/<int:pk>/decide/', verification_decide_view, name='verification_decide'),
    path('<int:pk>/ghana-card/<str:side>/', ghana_card_image_view, name='ghana_card_image'),

    # Admin CRUD (item 1)
    path('admin/', user_admin_list_view, name='user_admin_list'),
    path('admin/create/', user_admin_create_view, name='user_admin_create'),
    path('admin/<int:pk>/edit/', user_admin_update_view, name='user_admin_update'),
    path('admin/<int:pk>/delete/', user_admin_delete_view, name='user_admin_delete'),

    path('<int:pk>/', user_detail_view, name='user_profile_detail'),
]
