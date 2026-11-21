import os
import shutil
import subprocess
from pathlib import Path
from celery import shared_task
from django.conf import settings
import imageio_ffmpeg
from .models import ComposedSong
from .composer_engine import synthesize_song_tracks


@shared_task
def produce_composed_song(song_id):
    song = ComposedSong.objects.get(id=song_id)
    song.status = 'PROCESSING'
    song.progress = 15
    song.progress_stage = "Sintetizando pistas instrumentales en la tonalidad elegida..."
    song.save()

    try:
        work_dir = Path(settings.MEDIA_ROOT) / 'temp_composer' / f'song_{song.id}'
        final_dir = Path(settings.MEDIA_ROOT) / 'composed' / f'user_{song.user.id}' / f'song_{song.id}'
        work_dir.mkdir(parents=True, exist_ok=True)
        final_dir.mkdir(parents=True, exist_ok=True)

        ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()

        synth_res = synthesize_song_tracks(
            out_dir=work_dir,
            musical_key=song.musical_key,
            genre=song.genre,
            bars=16
        )

        song.bpm = synth_res['bpm']
        song.chord_progression = synth_res['chords_list']
        song.progress = 55
        song.progress_stage = "Codificando stems y mezclando arreglo musical..."
        song.save(update_fields=['bpm', 'chord_progression', 'progress', 'progress_stage'])

        wav_paths = synth_res['paths']
        active_wavs = []

        # Guardar stems individuales en MP3
        for inst_key, enabled, field_name in [
            ('drums', song.include_drums, 'drums_stem'),
            ('bass', song.include_bass, 'bass_stem'),
            ('chords', song.include_chords, 'chords_stem'),
            ('melody', song.include_melody, 'melody_stem'),
        ]:
            mp3_out = final_dir / f"{inst_key}.mp3"
            subprocess.run([
                ffmpeg_exe, "-y", "-i", str(wav_paths[inst_key]), "-b:a", "320k", str(mp3_out)
            ], check=True, capture_output=True)
            rel_p = os.path.relpath(mp3_out, settings.MEDIA_ROOT).replace("\\", "/")
            setattr(song, field_name, rel_p)
            if enabled:
                active_wavs.append(str(wav_paths[inst_key]))

        if not active_wavs:
            active_wavs = [str(wav_paths['chords'])]

        # Mezcla maestra de los instrumentos seleccionados (+ voz grabada si existe)
        mix_mp3 = final_dir / "cancion_completa.mp3"
        cmd = [ffmpeg_exe, "-y"]
        for w in active_wavs:
            cmd.extend(["-i", w])

        has_vocal = bool(song.user_vocal_track and Path(song.user_vocal_track.path).exists())
        if has_vocal:
            cmd.extend(["-i", str(song.user_vocal_track.path)])
            vocal_idx = len(active_wavs)
            inst_inputs = "".join(f"[{i}:a]" for i in range(len(active_wavs)))
            filter_str = (
                f"{inst_inputs}amix=inputs={len(active_wavs)}:duration=longest:normalize=0[inst];"
                f"[{vocal_idx}:a]highpass=f=85,acompressor=threshold=-18dB:ratio=3,aecho=0.8:0.88:40:0.2,volume=1.3[vox];"
                f"[inst][vox]amix=inputs=2:duration=first:normalize=0[out]"
            )
        else:
            inst_inputs = "".join(f"[{i}:a]" for i in range(len(active_wavs)))
            filter_str = f"{inst_inputs}amix=inputs={len(active_wavs)}:duration=longest:normalize=0[out]"

        cmd.extend(["-filter_complex", filter_str, "-map", "[out]", "-b:a", "320k", str(mix_mp3)])
        subprocess.run(cmd, check=True, capture_output=True)

        song.full_mix_audio = os.path.relpath(mix_mp3, settings.MEDIA_ROOT).replace("\\", "/")
        song.status = 'COMPLETED'
        song.progress = 100
        song.progress_stage = "¡Canción compuesta y producida!"
        song.save()

        shutil.rmtree(work_dir, ignore_errors=True)

    except Exception as e:
        song.status = 'FAILED'
        song.error_message = str(e)
        song.save()
