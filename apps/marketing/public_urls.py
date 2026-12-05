from django.urls import path

from . import views

urlpatterns = [
    path('u/<uuid:token>/', views.unsubscribe_view, name='unsubscribe'),
    path('c/<uuid:token>/', views.click_view, name='click'),
]
