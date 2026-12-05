from django.urls import path

from . import views

app_name = 'media_library'

urlpatterns = [
    path('', views.index_view, name='index'),
    path('api/list/', views.api_list, name='api_list'),
    path('api/upload/', views.api_upload, name='api_upload'),
    path('api/delete/', views.api_delete, name='api_delete'),
    path('api/rename/', views.api_rename, name='api_rename'),
]
