import json
import shutil
import tempfile
import subprocess
from pathlib import Path
from django.conf import settings
from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse, HttpResponse
from django.contrib import messages
import imageio_ffmpeg
from apps.accounts.decorators import module_required
from .models import ComposedSong
from .tasks import produce_composed_song
from .composer_engine import generate_lyrics_from_idea


@module_required('music_creator')
def composer_home(request):
    songs = ComposedSong.objects.filter(user=request.user).order_by('-created_at')
    usage = request.user.profile.get_monthly_usage()

    if request.method == 'POST':
        if not usage['can_create']:
            messages.error(request, f"Has alcanzado tu límite mensual de {usage['limit']} canciones.")
            return redirect('music_creator:home')

        title = request.POST.get('title', '').strip()
        idea_prompt = request.POST.get('idea_prompt', '').strip()
        lyrics = request.POST.get('lyrics', '').strip()
        musical_key = request.POST.get('musical_key', 'Am')
        genre = request.POST.get('genre', 'pop_rock')
        vocal_file = request.FILES.get('user_vocal_track')

        if not title:
            messages.error(request, "Ingresa un título para tu canción.")
            return redirect('music_creator:home')

        if not lyrics:
            lyrics = generate_lyrics_from_idea(idea_prompt or title, genre, musical_key)

        song = ComposedSong.objects.create(
            user=request.user,
            title=title,
            idea_prompt=idea_prompt,
            lyrics=lyrics,
            musical_key=musical_key,
            genre=genre,
            include_drums=request.POST.get('include_drums') == 'on',
            include_bass=request.POST.get('include_bass') == 'on',
            include_chords=request.POST.get('include_chords') == 'on',
            include_melody=request.POST.get('include_melody') == 'on',
            user_vocal_track=vocal_file,
            status='PENDING',
            progress=5,
            progress_stage="Iniciando estudio de composición..."
        )

        produce_composed_song.delay(song.id)
        messages.success(request, "Produciendo arreglos instrumentales en tu tonalidad...")
        return redirect('music_creator:detail', song_id=song.id)

    return render(request, 'music_creator/home.html', {
        'songs': songs,
        'usage': usage,
        'genre_choices': ComposedSong.GENRE_CHOICES,
        'key_choices': ComposedSong.KEY_CHOICES,
    })


@module_required('music_creator')
def generate_lyrics_api(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Método no permitido'}, status=405)
    data = json.loads(request.body.decode('utf-8'))
    idea = data.get('idea', '')
    genre = data.get('genre', 'pop_rock')
    key = data.get('musical_key', 'Am')
    lyrics = generate_lyrics_from_idea(idea, genre, key)
    return JsonResponse({'lyrics': lyrics})


@module_required('music_creator')
def song_detail(request, song_id):
    song = get_object_or_404(ComposedSong, id=song_id, user=request.user)

    # Variar la canción creada a otro género musical o cambiarle los instrumentos/tonalidad
    if request.method == 'POST' and song.status == 'COMPLETED':
        new_genre = request.POST.get('new_genre', song.genre)
        new_key = request.POST.get('new_key', song.musical_key)
        updated_lyrics = request.POST.get('lyrics', song.lyrics).strip()

        song.genre = new_genre
        song.musical_key = new_key
        song.lyrics = updated_lyrics
        song.status = 'PENDING'
        song.progress = 5
        song.progress_stage = f"Transformando arreglo al género {song.get_genre_display()}..."
        song.save()

        produce_composed_song.delay(song.id)
        messages.success(request, "Regenerando versión con el nuevo género y tonalidad...")
        return redirect('music_creator:detail', song_id=song.id)

    return render(request, 'music_creator/detail.html', {
        'song': song,
        'genre_choices': ComposedSong.GENRE_CHOICES,
        'key_choices': ComposedSong.KEY_CHOICES,
    })


@module_required('music_creator')
def song_status_api(request, song_id):
    song = get_object_or_404(ComposedSong, id=song_id, user=request.user)
    return JsonResponse({
        'status': song.status,
        'progress': song.progress,
        'progress_stage': song.progress_stage,
        'error_message': song.error_message
    })


@module_required('music_creator')
def export_transposed_song(request, song_id):
    """Descarga la canción compuesta subida o bajada N semitonos."""
    song = get_object_or_404(ComposedSong, id=song_id, user=request.user)
    semitones = int(request.GET.get('semitones', 0))
    if not song.full_mix_audio:
        return redirect('music_creator:detail', song_id=song.id)

    if semitones == 0:
        data = Path(song.full_mix_audio.path).read_bytes()
    else:
        ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
        pitch_factor = 2 ** (semitones / 12.0)
        atempo_val = 1.0 / pitch_factor
        with tempfile.TemporaryDirectory() as tmpdir:
            out_p = Path(tmpdir) / "transposed.mp3"
            cmd = [
                ffmpeg_exe, "-y", "-i", str(song.full_mix_audio.path),
                "-af", f"asetrate=44100*{pitch_factor:.6f},aresample=44100,atempo={atempo_val:.6f}",
                "-b:a", "320k", str(out_p)
            ]
            subprocess.run(cmd, check=True, capture_output=True)
            data = out_p.read_bytes()

    response = HttpResponse(data, content_type='audio/mpeg')
    safe_title = "".join(c for c in song.title if c.isalnum() or c in (' ', '-', '_')).strip() or "Cancion"
    response['Content-Disposition'] = f'attachment; filename="{safe_title}_{semitones:+d}st.mp3"'
    return response


@module_required('music_creator')
def delete_song(request, song_id):
    song = get_object_or_404(ComposedSong, id=song_id, user=request.user)
    if request.method == 'POST':
        if song.user_vocal_track and Path(song.user_vocal_track.path).exists():
            Path(song.user_vocal_track.path).unlink(missing_ok=True)
        s_dir = Path(settings.MEDIA_ROOT) / 'composed' / f'user_{song.user.id}' / f'song_{song.id}'
        shutil.rmtree(s_dir, ignore_errors=True)
        song.delete()
        messages.success(request, "Canción eliminada del disco correctamente.")
    return redirect('music_creator:home')
