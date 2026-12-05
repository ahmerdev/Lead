from django.urls import path

from . import views

app_name = 'site'

urlpatterns = [
    path('<slug:slug>/', views.home_view, name='home'),
    path('<slug:slug>/about/', views.about_view, name='about'),
    path('<slug:slug>/services/', views.services_view, name='services'),
    path('<slug:slug>/services/<slug:service_slug>/', views.service_detail_view, name='service'),
    path('<slug:slug>/portfolio/', views.portfolio_view, name='portfolio'),
    path('<slug:slug>/case-studies/', views.case_studies_view, name='case_studies'),
    path('<slug:slug>/case-studies/<slug:case_slug>/', views.case_study_detail_view, name='case_study'),
    path('<slug:slug>/contact/', views.contact_view, name='contact'),
    path('<slug:slug>/free-audit/', views.audit_view, name='audit'),
    path('<slug:slug>/thank-you/', views.thanks_view, name='thanks'),
]
