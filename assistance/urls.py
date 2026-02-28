from django.urls import path
from .views import (
    APIRootView,
    AssistanceRequestCreateView,
    AssistanceRequestCompleteView,
    AssistanceRequestCancelView,
)

urlpatterns = [
    path('', APIRootView.as_view()),
    path('requests/', AssistanceRequestCreateView.as_view()),
    path('requests/<int:request_id>/complete/', AssistanceRequestCompleteView.as_view()),
    path('requests/<int:request_id>/cancel/', AssistanceRequestCancelView.as_view()),
]
