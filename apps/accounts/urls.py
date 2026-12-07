from django.urls import path
from . import views, backup_views

app_name = 'accounts'

urlpatterns = [
    path('profile/', views.profile_view, name='profile'),
    path('settings/', views.settings_view, name='settings'),
    # Database backups (super admin only)
    path('backup/create/', backup_views.backup_create_view, name='backup_create'),
    path('backup/import/', backup_views.backup_import_view, name='backup_import'),
    path('backup/<str:name>/download/', backup_views.backup_download_view, name='backup_download'),
    path('backup/<str:name>/delete/', backup_views.backup_delete_view, name='backup_delete'),
    path('backup/<str:name>/restore/', backup_views.backup_restore_view, name='backup_restore'),
    path('workspace/switch/<int:workspace_id>/', views.switch_workspace_view, name='switch_workspace'),

    # Super Admin Control
    path('super-admin/', views.super_admin_dashboard_view, name='super_admin'),
    path('super-admin/settings/', views.super_admin_settings_view, name='super_admin_settings'),
    path('super-admin/approve/<int:user_id>/', views.super_admin_approve_user_view, name='super_admin_approve'),
    path('super-admin/reject/<int:user_id>/', views.super_admin_reject_user_view, name='super_admin_reject'),
    path('super-admin/toggle-admin/<int:user_id>/', views.super_admin_toggle_admin_view, name='super_admin_toggle_admin'),
    path('super-admin/delete/<int:user_id>/', views.super_admin_delete_user_view, name='super_admin_delete'),
    path('super-admin/create-user/', views.super_admin_create_user_view, name='super_admin_create_user'),
]
