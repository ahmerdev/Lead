from django.urls import path

from . import views

urlpatterns = [
    path('<slug:slug>/start/', views.public_start, name='start'),
    path('<slug:slug>/send/', views.public_send, name='send'),
    path('<slug:slug>/poll/', views.public_poll, name='poll'),
]
