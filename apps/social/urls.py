from django.urls import path

from . import views

app_name = 'social'

urlpatterns = [
    path('', views.posts_view, name='posts'),
    path('connection/', views.connection_view, name='connection'),
    path('posts/new/', views.post_create_view, name='post_add'),
    path('posts/<int:pk>/edit/', views.post_edit_view, name='post_edit'),
    path('posts/<int:pk>/publish/', views.post_publish_view, name='post_publish'),
    path('posts/<int:pk>/unschedule/', views.post_unschedule_view, name='post_unschedule'),
    path('posts/<int:pk>/delete/', views.post_delete_view, name='post_delete'),
    path('ideas/', views.ideas_view, name='ideas'),
    path('ads/', views.ads_view, name='ads'),
    path('ads/new/', views.ad_create_view, name='ad_add'),
    path('ads/<int:pk>/edit/', views.ad_edit_view, name='ad_edit'),
    path('ads/<int:pk>/launch/', views.ad_launch_view, name='ad_launch'),
    path('ads/<int:pk>/activate/', views.ad_activate_view, name='ad_activate'),
    path('ads/<int:pk>/pause/', views.ad_pause_view, name='ad_pause'),
    path('ads/<int:pk>/sync/', views.ad_sync_view, name='ad_sync'),
    path('ads/<int:pk>/delete/', views.ad_delete_view, name='ad_delete'),
]
