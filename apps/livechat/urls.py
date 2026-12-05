from django.urls import path

from . import views

app_name = 'livechat'

urlpatterns = [
    path('', views.inbox_view, name='inbox'),
    path('api/sessions/', views.api_sessions, name='api_sessions'),
    path('api/<int:pk>/messages/', views.api_messages, name='api_messages'),
    path('api/<int:pk>/reply/', views.api_reply, name='api_reply'),
    path('api/<int:pk>/status/', views.api_status, name='api_status'),
    path('api/<int:pk>/delete/', views.api_delete, name='api_delete'),
    path('api/clear-closed/', views.api_clear_closed, name='api_clear_closed'),
]
