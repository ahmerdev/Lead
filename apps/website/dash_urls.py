from django.urls import path

from . import dash_views as v

app_name = 'website'

urlpatterns = [
    path('', v.overview_view, name='overview'),
    path('start/', v.start_view, name='start'),
    path('toggle/', v.toggle_view, name='toggle'),
    path('settings/', v.settings_view, name='settings'),
    path('services/', v.services_view, name='services'),
    path('services/add/', v.service_edit_view, name='service_add'),
    path('services/<int:pk>/edit/', v.service_edit_view, name='service_edit'),
    path('services/<int:pk>/delete/', v.service_delete_view, name='service_delete'),
    path('case-studies/', v.cases_view, name='cases'),
    path('case-studies/add/', v.case_edit_view, name='case_add'),
    path('case-studies/<int:pk>/edit/', v.case_edit_view, name='case_edit'),
    path('case-studies/<int:pk>/delete/', v.case_delete_view, name='case_delete'),
    path('inquiries/', v.inquiries_view, name='inquiries'),
    path('inquiries/<int:pk>/action/', v.inquiry_action_view, name='inquiry_action'),
]
