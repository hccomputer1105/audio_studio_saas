from django.urls import path
from . import views

app_name = 'music_creator'

urlpatterns = [
    path('', views.composer_home, name='home'),
    path('api/generate-lyrics/', views.generate_lyrics_api, name='generate_lyrics_api'),
    path('song/<int:song_id>/', views.song_detail, name='detail'),
    path('song/<int:song_id>/export-transposed/', views.export_transposed_song, name='export_transposed'),
    path('song/<int:song_id>/delete/', views.delete_song, name='delete_song'),
    path('api/status/<int:song_id>/', views.song_status_api, name='status_api'),
]
