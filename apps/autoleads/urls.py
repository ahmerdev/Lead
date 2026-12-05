from django.urls import path

from . import views

app_name = 'autoleads'

urlpatterns = [
    path('', views.dashboard_view, name='dashboard'),
    path('new/', views.agent_create_view, name='agent_create'),
    path('<int:pk>/edit/', views.agent_edit_view, name='agent_edit'),
    path('<int:pk>/action/', views.agent_action_view, name='agent_action'),
    path('runs/<int:pk>/', views.run_detail_view, name='run_detail'),
    path('runs/<int:pk>/status/', views.run_status_view, name='run_status'),
]
