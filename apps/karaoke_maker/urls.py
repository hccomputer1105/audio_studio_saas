from django.urls import path
from . import views

app_name = 'karaoke_maker'

urlpatterns = [
    path('', views.karaoke_home, name='home'),
    path('video/<int:project_id>/', views.karaoke_detail, name='detail'),
    path('video/<int:project_id>/cover/', views.record_cover_mix, name='record_cover'),
    path('video/<int:project_id>/delete/', views.delete_karaoke, name='delete_karaoke'),
    path('api/status/<int:project_id>/', views.karaoke_status_api, name='status_api'),

    # Modo Sala / Fiesta por QR
    path('party/', views.party_host_room, name='party_host'),
    path('party/<str:room_code>/next/', views.party_next_song, name='party_next'),
    path('party/<str:room_code>/api/', views.party_queue_status_api, name='party_api'),
    path('party/join/<str:room_code>/', views.party_guest_mobile, name='party_guest'),
]
