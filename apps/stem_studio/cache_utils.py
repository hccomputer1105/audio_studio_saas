import os
import shutil
import hashlib
from pathlib import Path
from django.conf import settings


def compute_uploaded_file_sha256(uploaded_file) -> str:
    """Calcula el hash SHA-256 de un archivo subido a Django sin saturar memoria."""
    hasher = hashlib.sha256()
    for chunk in uploaded_file.chunks(chunk_size=65536):
        hasher.update(chunk)
    uploaded_file.seek(0)
    return hasher.hexdigest()


def try_reuse_stem_cache(new_project) -> bool:
    """
    Busca otro AudioProject ya completado con el mismo audio_hash.
    Si existe y sus stems siguen en disco, los clona al nuevo proyecto al instante.
    """
    from .models import AudioProject, StemTrack

    if not new_project.audio_hash:
        return False

    cached_candidates = (
        AudioProject.objects
        .filter(audio_hash=new_project.audio_hash, status='COMPLETED')
        .exclude(id=new_project.id)
        .order_by('-created_at')
    )

    for cached in cached_candidates:
        cached_stems = list(cached.stems.all())
        if not cached_stems:
            continue

        # Verificar que todos los archivos físicos existan
        if not all(Path(s.audio_file.path).exists() for s in cached_stems):
            continue

        dest_dir = Path(settings.MEDIA_ROOT) / 'stems' / f'user_{new_project.user.id}' / f'project_{new_project.id}'
        dest_dir.mkdir(parents=True, exist_ok=True)

        new_project.stems.all().delete()
        for s in cached_stems:
            src_path = Path(s.audio_file.path)
            dest_path = dest_dir / src_path.name
            shutil.copy2(src_path, dest_path)

            rel_path = os.path.relpath(dest_path, settings.MEDIA_ROOT).replace("\\", "/")
            StemTrack.objects.create(
                project=new_project,
                instrument=s.instrument,
                audio_file=rel_path
            )

        new_project.musical_key = cached.musical_key
        new_project.bpm = cached.bpm
        new_project.chords_timeline = cached.chords_timeline
        new_project.notes_timeline = cached.notes_timeline
        new_project.lyrics_chords_data = cached.lyrics_chords_data
        new_project.status = 'COMPLETED'
        new_project.progress = 100
        new_project.progress_stage = "⚡ Recuperado al instante desde caché IA (SHA-256)"
        new_project.save()
        return True

    return False


def try_reuse_karaoke_cache(new_project) -> bool:
    """
    Busca otro KaraokeProject con el mismo audio_hash e idioma que ya haya pasado
    la fase de Demucs + Whisper ('REVIEW_LYRICS' o 'COMPLETED').
    """
    from .models import KaraokeProject

    if not new_project.audio_hash:
        return False

    cached_candidates = (
        KaraokeProject.objects
        .filter(
            audio_hash=new_project.audio_hash,
            language=new_project.language,
            status__in=['REVIEW_LYRICS', 'COMPLETED']
        )
        .exclude(id=new_project.id)
        .order_by('-created_at')
    )

    for cached in cached_candidates:
        if not cached.instrumental_audio or not Path(cached.instrumental_audio.path).exists():
            continue

        dest_dir = Path(settings.MEDIA_ROOT) / 'karaokes' / f'user_{new_project.user.id}' / f'project_{new_project.id}'
        dest_dir.mkdir(parents=True, exist_ok=True)

        # Copiar instrumental
        src_inst = Path(cached.instrumental_audio.path)
        dest_inst = dest_dir / "instrumental_sin_voz.mp3"
        shutil.copy2(src_inst, dest_inst)
        new_project.instrumental_audio = os.path.relpath(dest_inst, settings.MEDIA_ROOT).replace("\\", "/")

        # Copiar voz guía si existe
        if cached.vocals_audio and Path(cached.vocals_audio.path).exists():
            src_voc = Path(cached.vocals_audio.path)
            dest_voc = dest_dir / "vocals_guia.mp3"
            shutil.copy2(src_voc, dest_voc)
            new_project.vocals_audio = os.path.relpath(dest_voc, settings.MEDIA_ROOT).replace("\\", "/")

        new_project.lyrics_text = cached.lyrics_text
        new_project.word_segments = cached.word_segments
        new_project.vocal_pitch_timeline = cached.vocal_pitch_timeline
        new_project.status = 'REVIEW_LYRICS'
        new_project.progress = 90
        new_project.progress_stage = "⚡ Pistas y letra recuperadas al instante desde caché IA (SHA-256)"
        new_project.save()
        return True

    return False

