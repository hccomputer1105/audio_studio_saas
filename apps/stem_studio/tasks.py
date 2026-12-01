import os
import sys
import subprocess
import shutil
from pathlib import Path
from celery import shared_task
from django.conf import settings
import imageio_ffmpeg
import whisper
from .models import AudioProject, StemTrack
from .music_analysis import (
    analyze_stem_chords,
    get_chord_at_time,
    separate_brass_stems,
    extract_instrument_sheet_notes,
)


def update_progress(project, pct: int, stage: str):
    project.progress = pct
    project.progress_stage = stage
    project.save(update_fields=['progress', 'progress_stage'])


@shared_task
def process_audio_stems(project_id):
    project = AudioProject.objects.get(id=project_id)
    project.status = 'PROCESSING'
    project.progress = 5
    project.progress_stage = "Iniciando motor de audio..."
    project.save()

    try:
        input_path = Path(project.original_file.path)
        temp_out_dir = Path(settings.MEDIA_ROOT) / 'temp_demucs' / f'project_{project.id}'
        final_out_dir = Path(settings.MEDIA_ROOT) / 'stems' / f'user_{project.user.id}' / f'project_{project.id}'
        
        temp_out_dir.mkdir(parents=True, exist_ok=True)
        final_out_dir.mkdir(parents=True, exist_ok=True)

        bin_dir = temp_out_dir / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        ffmpeg_exe = bin_dir / "ffmpeg.exe"
        if not ffmpeg_exe.exists():
            shutil.copy2(imageio_ffmpeg.get_ffmpeg_exe(), ffmpeg_exe)

        env = os.environ.copy()
        env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
        env["PYTHONPATH"] = str(settings.BASE_DIR) + os.pathsep + env.get("PYTHONPATH", "")
        os.environ["PATH"] = env["PATH"]

        update_progress(project, 15, "Normalizando audio de entrada (FFmpeg)...")
        clean_wav = temp_out_dir / "input_clean.wav"
        subprocess.run([
            str(ffmpeg_exe), "-y", "-i", str(input_path),
            "-ar", "44100", "-ac", "2", str(clean_wav)
        ], check=True, capture_output=True, text=True, env=env)

        update_progress(project, 28, "Separando Piano, Voz, Guitarra, Bajo y Batería con IA (Demucs)...")
        cmd = [
            sys.executable, "-m", "demucs",
            "-n", "htdemucs_6s",
            "-o", str(temp_out_dir),
            str(clean_wav)
        ]
        subprocess.run(cmd, check=True, capture_output=True, text=True, env=env)

        generated_dir = temp_out_dir / "htdemucs_6s" / "input_clean"
        other_wav = generated_dir / "other.wav"

        update_progress(project, 55, "Aislando Trompeta y Trombón de la sección de metales...")
        brass_wavs = {}
        if other_wav.exists():
            brass_wavs = separate_brass_stems(str(other_wav), temp_out_dir, str(ffmpeg_exe))

        # Mapa completo de 8 pistas individuales
        all_wav_sources = {
            'vocals': generated_dir / "vocals.wav",
            'piano': generated_dir / "piano.wav",
            'trumpet': brass_wavs.get('trumpet'),
            'trombone': brass_wavs.get('trombone'),
            'guitar': generated_dir / "guitar.wav",
            'bass': generated_dir / "bass.wav",
            'drums': generated_dir / "drums.wav",
            'other': other_wav,
        }

        harmonic_instruments = ['piano', 'trumpet', 'trombone', 'guitar', 'bass', 'other']
        project.stems.all().delete()
        chords_timeline = {}
        notes_timeline = {}

        full_timeline, detected_key, detected_bpm = analyze_stem_chords(str(clean_wav))
        chords_timeline["full"] = full_timeline

        update_progress(project, 65, "Transcribiendo notas (do-re-mi) y acordes por instrumento...")
        ordered_keys = ['vocals', 'piano', 'trumpet', 'trombone', 'guitar', 'bass', 'drums', 'other']

        for idx, inst in enumerate(ordered_keys):
            src_wav = all_wav_sources.get(inst)
            if src_wav and Path(src_wav).exists():
                dest_mp3 = final_out_dir / f"{inst}.mp3"
                subprocess.run([
                    str(ffmpeg_exe), "-y", "-i", str(src_wav),
                    "-b:a", "320k", str(dest_mp3)
                ], check=True, capture_output=True, text=True, env=env)
                
                relative_path = os.path.relpath(dest_mp3, settings.MEDIA_ROOT).replace("\\", "/")
                StemTrack.objects.create(
                    project=project,
                    instrument=inst,
                    audio_file=relative_path
                )

                if inst in harmonic_instruments:
                    inst_tl, _, _ = analyze_stem_chords(str(src_wav))
                    chords_timeline[inst] = inst_tl
                elif inst == 'drums':
                    chords_timeline[inst] = []
                elif inst == 'vocals':
                    chords_timeline[inst] = full_timeline

                if inst != 'drums':
                    notes_timeline[inst] = extract_instrument_sheet_notes(
                        str(src_wav), detected_bpm, inst, full_timeline
                    )

            update_progress(project, 65 + (idx + 1) * 3, f"Generando partitura de {inst}...")

        update_progress(project, 90, "Transcribiendo letra y generando cifrado musical...")
        vocals_wav = generated_dir / "vocals.wav"
        lyrics_chords_data = []
        if vocals_wav.exists():
            model = whisper.load_model("small")
            res = model.transcribe(str(vocals_wav), fp16=False)
            for seg in res.get("segments", []):
                text = seg.get("text", "").strip()
                if not text:
                    continue
                start_t = float(seg.get("start", 0))
                end_t = float(seg.get("end", start_t + 1))
                mid_t = (start_t + end_t) / 2.0

                chord_start = get_chord_at_time(full_timeline, start_t)
                chord_mid = get_chord_at_time(full_timeline, mid_t)

                line_chords = []
                if chord_start != "-":
                    line_chords.append({"pos": 0, "chord": chord_start})
                if chord_mid != "-" and chord_mid != chord_start and len(text) > 12:
                    line_chords.append({"pos": len(text) // 2, "chord": chord_mid})

                lyrics_chords_data.append({
                    "start": round(start_t, 2),
                    "end": round(end_t, 2),
                    "text": text,
                    "chords": line_chords
                })

        project.musical_key = detected_key
        project.bpm = detected_bpm
        project.chords_timeline = chords_timeline
        project.notes_timeline = notes_timeline
        project.lyrics_chords_data = lyrics_chords_data
        project.status = 'COMPLETED'
        project.progress = 100
        project.progress_stage = "¡Proceso completado!"
        project.save()

        shutil.rmtree(temp_out_dir, ignore_errors=True)

    except subprocess.CalledProcessError as e:
        project.status = 'FAILED'
        project.error_message = f"Error en proceso de audio: {e.stderr}"
        project.save()
    except Exception as e:
        project.status = 'FAILED'
        project.error_message = str(e)
        project.save()
