from django.urls import path
from . import views

app_name = 'muse'

urlpatterns = [
    path('', views.dashboard_view, name='dashboard'),
    path('searches/create/', views.search_create_view, name='search_create'),
    path('searches/<int:pk>/action/', views.query_action_view, name='query_action'),
    path('runs/<int:pk>/', views.run_detail_view, name='run_detail'),
    path('runs/<int:pk>/status/', views.run_status_api, name='run_status_api'),
    path('leads/<int:pk>/action/', views.lead_action_view, name='lead_action'),
    path('leads/<int:pk>/outreach/', views.outreach_modal_view, name='lead_outreach'),
    path('export/csv/', views.export_csv_view, name='export_csv'),
    path('export/excel/', views.export_excel_view, name='export_excel'),
]
