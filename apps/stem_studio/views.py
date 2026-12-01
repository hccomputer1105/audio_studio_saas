import io
import json
import shutil
import zipfile
import tempfile
import subprocess
from pathlib import Path
from django.conf import settings
from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse, HttpResponse
from django.contrib import messages
import imageio_ffmpeg
from apps.accounts.decorators import module_required
from .models import AudioProject
from .tasks import process_audio_stems
from .music_analysis import generate_instrument_sheet_pdf, INSTRUMENT_LABELS
from .cache_utils import compute_uploaded_file_sha256, try_reuse_stem_cache


@module_required('stem_studio')
def studio_home(request):
    projects = AudioProject.objects.filter(user=request.user).order_by('-created_at')
    usage = request.user.profile.get_monthly_usage()
    
    if request.method == 'POST':
        if not usage['can_create']:
            messages.error(request, f"Has alcanzado tu límite mensual de {usage['limit']} canciones. Actualiza tu plan para continuar.")
            return redirect('stem_studio:home')

        title = request.POST.get('title')
        audio_file = request.FILES.get('original_file')
        
        if not title or not audio_file:
            messages.error(request, "Debes ingresar un título y subir o grabar un audio.")
            return redirect('stem_studio:home')

        max_mb = 50
        if not (request.user.is_owner or request.user.is_superuser) and request.user.profile.role:
            max_mb = request.user.profile.role.max_file_size_mb

        if audio_file.size > max_mb * 1024 * 1024:
            messages.error(request, f"El archivo supera el límite de {max_mb} MB permitido para tu rol.")
            return redirect('stem_studio:home')

        file_hash = compute_uploaded_file_sha256(audio_file)

        project = AudioProject.objects.create(
            user=request.user,
            title=title,
            original_file=audio_file,
            audio_hash=file_hash,
            status='PENDING',
            progress=0,
            progress_stage="Verificando huella de audio..."
        )

        if try_reuse_stem_cache(project):
            messages.success(request, "⚡ ¡Canción reconocida en caché! Pistas y partituras cargadas al instante.")
        else:
            process_audio_stems.delay(project.id)
            messages.success(request, "Audio enviado. Separando Piano, Trompeta, Trombón y generando partituras...")

        return redirect('stem_studio:project_detail', project_id=project.id)

    return render(request, 'stem_studio/home.html', {
        'projects': projects,
        'usage': usage,
    })


@module_required('stem_studio')
def project_detail(request, project_id):
    project = get_object_or_404(AudioProject, id=project_id, user=request.user)
    return render(request, 'stem_studio/project_detail.html', {
        'project': project,
        'chords_timeline_json': json.dumps(project.chords_timeline or {}),
        'notes_timeline_json': json.dumps(project.notes_timeline or {}),
        'lyrics_chords_json': json.dumps(project.lyrics_chords_data or []),
    })


@module_required('stem_studio')
def project_status_api(request, project_id):
    project = get_object_or_404(AudioProject, id=project_id, user=request.user)
    return JsonResponse({
        'status': project.status,
        'progress': project.progress,
        'progress_stage': project.progress_stage,
        'error_message': project.error_message
    })


@module_required('stem_studio')
def download_stems_zip(request, project_id):
    project = get_object_or_404(AudioProject, id=project_id, user=request.user)
    stems = project.stems.all()
    if not stems:
        messages.error(request, "Este proyecto no tiene pistas generadas.")
        return redirect('stem_studio:project_detail', project_id=project.id)

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
        for stem in stems:
            file_path = Path(stem.audio_file.path)
            if file_path.exists():
                zf.write(file_path, arcname=f"{stem.instrument}.mp3")

    buffer.seek(0)
    safe_title = "".join(c for c in project.title if c.isalnum() or c in (' ', '-', '_')).strip() or "Stems"
    response = HttpResponse(buffer.getvalue(), content_type='application/zip')
    response['Content-Disposition'] = f'attachment; filename="{safe_title}_Stems.zip"'
    return response


@module_required('stem_studio')
def delete_project(request, project_id):
    project = get_object_or_404(AudioProject, id=project_id, user=request.user)
    if request.method == 'POST':
        if project.original_file and Path(project.original_file.path).exists():
            Path(project.original_file.path).unlink(missing_ok=True)
        stems_dir = Path(settings.MEDIA_ROOT) / 'stems' / f'user_{project.user.id}' / f'project_{project.id}'
        shutil.rmtree(stems_dir, ignore_errors=True)
        project.delete()
        messages.success(request, "Proyecto y archivos eliminados del disco correctamente.")
    return redirect('stem_studio:home')


@module_required('stem_studio')
def download_chords_pdf(request, project_id):
    project = get_object_or_404(AudioProject, id=project_id, user=request.user)
    semitones = int(request.GET.get('semitones', 0))
    instrument = request.GET.get('instrument', 'piano')
    pdf_bytes = generate_instrument_sheet_pdf(project, instrument=instrument, semitones=semitones)

    inst_name = INSTRUMENT_LABELS.get(instrument, instrument).replace(' ', '_')
    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    safe_title = "".join(c for c in project.title if c.isalnum() or c in (' ', '-', '_')).strip() or "Partitura"
    response['Content-Disposition'] = f'attachment; filename="{safe_title}_{inst_name}_Partitura.pdf"'
    return response


@module_required('stem_studio')
def export_custom_mix(request, project_id):
    project = get_object_or_404(AudioProject, id=project_id, user=request.user)
    if request.method != 'POST':
        return JsonResponse({'error': 'Método no permitido'}, status=405)

    data = json.loads(request.body.decode('utf-8'))
    volumes = data.get('volumes', {})
    semitones = int(data.get('semitones', 0))
    tempo = float(data.get('tempo', 1.0))
    out_format = data.get('format', 'mp3').lower()
    if out_format not in ('mp3', 'wav'):
        out_format = 'mp3'

    stems = list(project.stems.all())
    if not stems:
        return JsonResponse({'error': 'No hay pistas disponibles'}, status=400)

    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()

    with tempfile.TemporaryDirectory() as tmpdir:
        out_file = Path(tmpdir) / f"mezcla.{out_format}"
        cmd = [ffmpeg_exe, "-y"]

        active_inputs = []
        filter_parts = []

        for idx, stem in enumerate(stems):
            vol = float(volumes.get(stem.instrument, 1.0))
            cmd.extend(["-i", str(stem.audio_file.path)])
            filter_parts.append(f"[{idx}:a]volume={vol:.3f}[a{idx}]")
            active_inputs.append(f"[a{idx}]")

        mix_inputs_str = "".join(active_inputs)
        filter_parts.append(f"{mix_inputs_str}amix=inputs={len(stems)}:duration=longest:normalize=0[mixed]")

        pitch_factor = 2 ** (semitones / 12.0)
        effective_atempo = tempo / pitch_factor
        atempo_filters = []
        rem = effective_atempo
        while rem > 2.0:
            atempo_filters.append("atempo=2.0")
            rem /= 2.0
        while rem < 0.5:
            atempo_filters.append("atempo=0.5")
            rem /= 0.5
        atempo_filters.append(f"atempo={rem:.5f}")

        post_chain = f"asetrate=44100*{pitch_factor:.6f},aresample=44100," + ",".join(atempo_filters)
        filter_parts.append(f"[mixed]{post_chain}[out]")

        cmd.extend(["-filter_complex", ";".join(filter_parts), "-map", "[out]"])
        if out_format == 'mp3':
            cmd.extend(["-b:a", "320k"])
        cmd.append(str(out_file))

        subprocess.run(cmd, check=True, capture_output=True)
        audio_bytes = out_file.read_bytes()

    mime = 'audio/mpeg' if out_format == 'mp3' else 'audio/wav'
    response = HttpResponse(audio_bytes, content_type=mime)
    safe_title = "".join(c for c in project.title if c.isalnum() or c in (' ', '-', '_')).strip() or "Mezcla"
    response['Content-Disposition'] = f'attachment; filename="{safe_title}_Mezcla.{out_format}"'
    return response
