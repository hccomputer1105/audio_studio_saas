import io
import json
import base64
import shutil
import tempfile
import subprocess
from pathlib import Path
import qrcode
from django.conf import settings
from django.urls import reverse
from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse
from django.contrib import messages
import imageio_ffmpeg
from apps.accounts.decorators import module_required
from apps.stem_studio.cache_utils import compute_uploaded_file_sha256, try_reuse_karaoke_cache
from .models import KaraokeProject, PartyRoom, PartyQueueItem
from .tasks import prepare_karaoke_lyrics, render_karaoke_final_video


@module_required('karaoke')
def karaoke_home(request):
    projects = KaraokeProject.objects.filter(user=request.user).order_by('-created_at')
    usage = request.user.profile.get_monthly_usage()

    if request.method == 'POST':
        if not usage['can_create']:
            messages.error(request, f"Has alcanzado tu límite mensual de {usage['limit']} canciones.")
            return redirect('karaoke_maker:home')

        title = request.POST.get('title')
        audio_file = request.FILES.get('original_audio')
        bg_image = request.FILES.get('background_image')
        language = request.POST.get('language', 'es')

        if not title or not audio_file:
            messages.error(request, "Debes ingresar el título y subir la canción.")
            return redirect('karaoke_maker:home')

        max_mb = 50
        if not (request.user.is_owner or request.user.is_superuser) and request.user.profile.role:
            max_mb = request.user.profile.role.max_file_size_mb

        if audio_file.size > max_mb * 1024 * 1024:
            messages.error(request, f"El audio supera el límite de {max_mb} MB de tu plan.")
            return redirect('karaoke_maker:home')

        file_hash = compute_uploaded_file_sha256(audio_file)

        project = KaraokeProject.objects.create(
            user=request.user,
            title=title,
            original_audio=audio_file,
            audio_hash=file_hash,
            background_image=bg_image,
            language=language,
            status='PENDING',
            progress=0,
            progress_stage="Verificando huella de audio..."
        )

        # Reutilizar separación vocal y transcripción si otro usuario ya procesó esta canción
        if try_reuse_karaoke_cache(project):
            messages.success(request, "⚡ ¡Canción reconocida en caché! Pistas y letra listas al instante para personalizar.")
        else:
            prepare_karaoke_lyrics.delay(project.id)
            messages.success(request, "Canción enviada. Separando voz y extrayendo letra palabra por palabra...")

        return redirect('karaoke_maker:detail', project_id=project.id)

    return render(request, 'karaoke_maker/home.html', {
        'projects': projects,
        'usage': usage,
    })


@module_required('karaoke')
def karaoke_detail(request, project_id):
    project = get_object_or_404(KaraokeProject, id=project_id, user=request.user)

    if request.method == 'POST' and project.status in ('REVIEW_LYRICS', 'COMPLETED'):
        segments = project.word_segments or []
        updated_segments = []
        full_lines = []

        for idx, seg in enumerate(segments):
            new_text = request.POST.get(f'line_text_{idx}', seg.get('text', '')).strip()
            seg['text'] = new_text
            updated_segments.append(seg)
            if new_text:
                full_lines.append(new_text)

        project.word_segments = updated_segments
        project.lyrics_text = "\n".join(full_lines)
        project.highlight_color = request.POST.get('highlight_color', '#00FFFF')
        project.font_family = request.POST.get('font_family', 'Arial')
        project.show_visualizer = request.POST.get('show_visualizer') == 'on'
        project.status = 'RENDERING'
        project.progress = 10
        project.progress_stage = "Iniciando renderizado de video..."
        project.save()

        render_karaoke_final_video.delay(project.id)
        messages.success(request, "Renderizando video karaoke con tus ajustes visuales...")
        return redirect('karaoke_maker:detail', project_id=project.id)

    return render(request, 'karaoke_maker/detail.html', {
        'project': project,
        'font_choices': KaraokeProject.FONT_CHOICES,
        'pitch_timeline_json': json.dumps(project.vocal_pitch_timeline or []),
    })


@module_required('karaoke')
def karaoke_status_api(request, project_id):
    project = get_object_or_404(KaraokeProject, id=project_id, user=request.user)
    return JsonResponse({
        'status': project.status,
        'progress': project.progress,
        'progress_stage': project.progress_stage,
        'error_message': project.error_message
    })


@module_required('karaoke')
def record_cover_mix(request, project_id):
    project = get_object_or_404(KaraokeProject, id=project_id, user=request.user)
    if request.method != 'POST':
        return JsonResponse({'error': 'Método no permitido'}, status=405)

    mic_file = request.FILES.get('vocal_recording')
    duet_mode = request.POST.get('duet_mode') == 'true'
    if not mic_file:
        return JsonResponse({'error': 'No se recibió audio grabado'}, status=400)

    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    final_dir = Path(settings.MEDIA_ROOT) / 'karaokes' / f'user_{project.user.id}' / f'project_{project.id}'
    final_dir.mkdir(parents=True, exist_ok=True)

    cover_mp3 = final_dir / "cover_estudio.mp3"
    cover_mp4 = final_dir / "cover_video.mp4"

    with tempfile.TemporaryDirectory() as tmpdir:
        raw_mic = Path(tmpdir) / "mic_raw.webm"
        with open(raw_mic, "wb") as f:
            for chunk in mic_file.chunks():
                f.write(chunk)

        inst_path = str(Path(project.instrumental_audio.path))
        vocal_fx = "highpass=f=85,acompressor=threshold=-18dB:ratio=3:attack=10:release=120,aecho=0.8:0.88:45:0.22,volume=1.35"

        if duet_mode and project.vocals_audio:
            orig_vocals = str(Path(project.vocals_audio.path))
            cmd_mix = [
                ffmpeg_exe, "-y",
                "-i", inst_path,
                "-i", str(raw_mic),
                "-i", orig_vocals,
                "-filter_complex",
                f"[0:a]volume=0.95[inst];[1:a]{vocal_fx}[mic];[2:a]volume=0.32[orig];[inst][mic][orig]amix=inputs=3:duration=first:normalize=0[out]",
                "-map", "[out]",
                "-b:a", "320k",
                str(cover_mp3)
            ]
        else:
            cmd_mix = [
                ffmpeg_exe, "-y",
                "-i", inst_path,
                "-i", str(raw_mic),
                "-filter_complex",
                f"[0:a]volume=0.95[inst];[1:a]{vocal_fx}[mic];[inst][mic]amix=inputs=2:duration=first:normalize=0[out]",
                "-map", "[out]",
                "-b:a", "320k",
                str(cover_mp3)
            ]

        subprocess.run(cmd_mix, check=True, capture_output=True)

        if project.output_video and Path(project.output_video.path).exists():
            cmd_vid = [
                ffmpeg_exe, "-y",
                "-i", str(project.output_video.path),
                "-i", str(cover_mp3),
                "-c:v", "copy",
                "-map", "0:v:0",
                "-map", "1:a:0",
                "-shortest",
                str(cover_mp4)
            ]
            subprocess.run(cmd_vid, check=True, capture_output=True)
            project.cover_video = str(cover_mp4.relative_to(settings.MEDIA_ROOT)).replace("\\", "/")

    project.cover_audio = str(cover_mp3.relative_to(settings.MEDIA_ROOT)).replace("\\", "/")
    project.save()

    return JsonResponse({
        'status': 'ok',
        'cover_audio_url': project.cover_audio.url,
        'cover_video_url': project.cover_video.url if project.cover_video else ''
    })


@module_required('karaoke')
def delete_karaoke(request, project_id):
    project = get_object_or_404(KaraokeProject, id=project_id, user=request.user)
    if request.method == 'POST':
        if project.original_audio and Path(project.original_audio.path).exists():
            Path(project.original_audio.path).unlink(missing_ok=True)
        if project.background_image and Path(project.background_image.path).exists():
            Path(project.background_image.path).unlink(missing_ok=True)
        k_dir = Path(settings.MEDIA_ROOT) / 'karaokes' / f'user_{project.user.id}' / f'project_{project.id}'
        shutil.rmtree(k_dir, ignore_errors=True)
        project.delete()
        messages.success(request, "Proyecto karaoke y archivos eliminados del disco.")
    return redirect('karaoke_maker:home')


@module_required('karaoke')
def party_host_room(request):
    room, _ = PartyRoom.objects.get_or_create(host=request.user, is_active=True)
    join_url = request.build_absolute_uri(reverse('karaoke_maker:party_guest', args=[room.code]))

    qr_img = qrcode.make(join_url)
    buf = io.BytesIO()
    qr_img.save(buf, format='PNG')
    qr_b64 = base64.b64encode(buf.getvalue()).decode('utf-8')

    queue_items = room.queue_items.filter(status__in=['QUEUED', 'PLAYING']).select_related('project')
    current_item = queue_items.filter(status='PLAYING').first()
    if not current_item and queue_items.exists():
        current_item = queue_items.first()
        current_item.status = 'PLAYING'
        current_item.save()

    upcoming_items = room.queue_items.filter(status='QUEUED').select_related('project')

    return render(request, 'karaoke_maker/party_host.html', {
        'room': room,
        'join_url': join_url,
        'qr_b64': qr_b64,
        'current_item': current_item,
        'upcoming_items': upcoming_items,
    })


@module_required('karaoke')
def party_next_song(request, room_code):
    room = get_object_or_404(PartyRoom, code=room_code, host=request.user)
    if request.method == 'POST':
        current = room.queue_items.filter(status='PLAYING').first()
        if current:
            current.status = 'DONE'
            current.save()
        next_up = room.queue_items.filter(status='QUEUED').first()
        if next_up:
            next_up.status = 'PLAYING'
            next_up.save()
    return redirect('karaoke_maker:party_host')


def party_queue_status_api(request, room_code):
    room = get_object_or_404(PartyRoom, code=room_code)
    items = list(room.queue_items.filter(status__in=['QUEUED', 'PLAYING']).values(
        'id', 'singer_name', 'status', 'project__title'
    ))
    return JsonResponse({'queue': items})


def party_guest_mobile(request, room_code):
    room = get_object_or_404(PartyRoom, code=room_code, is_active=True)
    catalog = KaraokeProject.objects.filter(user=room.host, status='COMPLETED').order_by('title')

    if request.method == 'POST':
        singer_name = request.POST.get('singer_name', '').strip() or "Invitado"
        project_id = request.POST.get('project_id')
        song = get_object_or_404(KaraokeProject, id=project_id, user=room.host, status='COMPLETED')
        PartyQueueItem.objects.create(room=room, project=song, singer_name=singer_name)
        messages.success(request, f"¡Listo {singer_name}! '{song.title}' fue agregada a la fila.")
        return redirect('karaoke_maker:party_guest', room_code=room.code)

    queue_items = room.queue_items.filter(status__in=['QUEUED', 'PLAYING']).select_related('project')
    return render(request, 'karaoke_maker/party_guest.html', {
        'room': room,
        'catalog': catalog,
        'queue_items': queue_items,
    })
