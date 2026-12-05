from django.urls import path

from . import views

app_name = 'marketing'

urlpatterns = [
    path('', views.campaign_list_view, name='list'),
    path('new/', views.campaign_create_view, name='create'),
    path('audience/', views.audience_preview_view, name='audience'),
    path('suppression/', views.suppression_view, name='suppression'),
    path('suppression/add/', views.suppression_add_view, name='suppression_add'),
    path('suppression/<int:pk>/remove/', views.suppression_remove_view, name='suppression_remove'),
    path('<int:pk>/', views.campaign_detail_view, name='detail'),
    path('<int:pk>/edit/', views.campaign_edit_view, name='edit'),
    path('<int:pk>/launch/', views.campaign_launch_view, name='launch'),
    path('<int:pk>/approve/', views.campaign_approve_view, name='approve'),
    path('<int:pk>/unapprove/', views.campaign_unapprove_view, name='unapprove'),
    path('<int:pk>/start/', views.campaign_start_view, name='start'),
    path('<int:pk>/toggle/', views.campaign_toggle_view, name='toggle'),
    path('<int:pk>/batch/', views.campaign_batch_view, name='batch'),
    path('<int:pk>/test/', views.campaign_test_view, name='test'),
    path('<int:pk>/duplicate/', views.campaign_duplicate_view, name='duplicate'),
    path('<int:pk>/delete/', views.campaign_delete_view, name='delete'),
]
