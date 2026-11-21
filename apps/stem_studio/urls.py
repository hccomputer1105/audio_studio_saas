from django.urls import path
from . import views

app_name = 'stem_studio'

urlpatterns = [
    path('', views.studio_home, name='home'),
    path('project/<int:project_id>/', views.project_detail, name='project_detail'),
    path('mixer/<int:project_id>/', views.project_detail, name='mixer'),
    path('api/status/<int:project_id>/', views.project_status_api, name='status_api'),
    path('project/<int:project_id>/zip/', views.download_stems_zip, name='download_zip'),
    path('project/<int:project_id>/delete/', views.delete_project, name='delete_project'),
    path('project/<int:project_id>/pdf/', views.download_chords_pdf, name='download_pdf'),
    path('project/<int:project_id>/export/', views.export_custom_mix, name='export_mix'),
]
