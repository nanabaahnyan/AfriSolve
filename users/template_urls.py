from django.urls import path
from .views import (
    user_detail_view,
    verification_queue_view,
    verification_review_view,
    verification_decide_view,
    ghana_card_image_view,
)

urlpatterns = [
    path('verification/', verification_queue_view, name='verification_queue'),
    path('verification/<int:pk>/review/', verification_review_view, name='verification_review'),
    path('verification/<int:pk>/decide/', verification_decide_view, name='verification_decide'),
    path('<int:pk>/ghana-card/<str:side>/', ghana_card_image_view, name='ghana_card_image'),
    path('<int:pk>/', user_detail_view, name='user_profile_detail'),
]
