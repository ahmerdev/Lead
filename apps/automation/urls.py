from django.urls import path
from . import views

app_name = 'automation'

urlpatterns = [
    path('', views.sequences_view, name='sequences'),
    path('new/', views.sequence_create_view, name='sequence_create'),
    path('replies/', views.replies_view, name='replies'),
    path('replies/check/', views.check_replies_view, name='check_replies'),
    path('replies/<int:reply_id>/send/', views.reply_send_view, name='reply_send'),
    path('replies/auto-check/', views.auto_check_replies_view, name='auto_check_replies'),
    path('approvals/', views.approvals_view, name='approvals'),
    path('approvals/approve-all/', views.approve_all_view, name='approve_all'),
    path('approvals/<int:draft_id>/', views.approval_action_view, name='approval_action'),
    path('searches/', views.searches_view, name='searches'),
    path('searches/new/', views.search_create_view, name='search_create'),
    path('searches/<int:search_id>/', views.search_action_view, name='search_action'),
    path('<int:pk>/', views.sequence_detail_view, name='sequence_detail'),
    path('<int:pk>/settings/', views.sequence_settings_view, name='sequence_settings'),
    path('<int:pk>/toggle/', views.sequence_toggle_view, name='sequence_toggle'),
    path('<int:pk>/send-now/', views.send_now_view, name='send_now'),
    path('<int:pk>/enroll/', views.enroll_view, name='enroll'),
    path('<int:pk>/steps/add/', views.step_add_view, name='step_add'),
    path('<int:pk>/steps/<int:step_id>/save/', views.step_save_view, name='step_save'),
    path('<int:pk>/steps/<int:step_id>/delete/', views.step_delete_view, name='step_delete'),
    path('<int:pk>/enrollments/<int:enrollment_id>/', views.enrollment_action_view, name='enrollment_action'),
]
