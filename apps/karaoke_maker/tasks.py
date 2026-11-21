import os
import sys
import subprocess
import shutil
from pathlib import Path
import numpy as np
import librosa
from celery import shared_task
from django.conf import settings
import imageio_ffmpeg
import whisper
from .models import KaraokeProject


def update_k_progress(project, pct: int, stage: str):
    project.progress = pct
    project.progress_stage = stage
    project.save(update_fields=['progress', 'progress_stage'])


def extract_vocal_pitch_timeline(vocals_wav_path: str, step_sec: float = 0.25) -> list:
    """Extrae la nota MIDI esperada cada 0.25s desde la pista vocal aislada para Pitch Scoring."""
    y, sr = librosa.load(vocals_wav_path, sr=16000, mono=True)
    if len(y) == 0:
        return []

    hop_length = 512
    f0 = librosa.yin(y, fmin=75, fmax=900, sr=sr, hop_length=hop_length)
    rms = librosa.feature.rms(y=y, hop_length=hop_length)[0]
    times = librosa.frames_to_time(np.arange(len(f0)), sr=sr, hop_length=hop_length)

    duration = times[-1] if len(times) > 0 else 0
    timeline = []
    t = 0.0
    while t <= duration:
        mask = (times >= t) & (times < t + step_sec)
        if np.any(mask):
            energy = float(np.mean(rms[mask]))
            valid_f0 = f0[mask]
            valid_f0 = valid_f0[(valid_f0 > 75) & (valid_f0 < 900)]
            if energy > 0.012 and len(valid_f0) > 0:
                median_hz = float(np.median(valid_f0))
                midi_val = int(round(69 + 12 * np.log2(median_hz / 440.0)))
                timeline.append({"t": round(t, 2), "midi": midi_val, "hz": round(median_hz, 1)})
            else:
                timeline.append({"t": round(t, 2), "midi": None, "hz": 0})
        t += step_sec
    return timeline


def format_ass_time(seconds: float) -> str:
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    centisecs = int(round((seconds - int(seconds)) * 100))
    if centisecs >= 100:
        centisecs = 99
    return f"{hrs}:{mins:02d}:{secs:02d}.{centisecs:02d}"


def hex_to_ass_bgr(hex_color: str) -> str:
    clean = hex_color.lstrip('#')
    if len(clean) != 6:
        return "&H0000FFFF"
    rr, gg, bb = clean[0:2], clean[2:4], clean[4:6]
    return f"&H00{bb.upper()}{gg.upper()}{rr.upper()}"


def build_karaoke_sweep_ass(word_segments, title: str, font_name: str, highlight_hex: str, ass_path: Path):
    ass_primary = hex_to_ass_bgr(highlight_hex)

    header = f"""[Script Info]
Title: {title}
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 720
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},48,{ass_primary},&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,3,2,5,45,45,40,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]

    for seg in word_segments:
        edited_text = seg.get('text', '').strip()
        if not edited_text:
            continue

        seg_start = float(seg.get('start', 0))
        seg_end = float(seg.get('end', seg_start + 1.5))
        orig_words = seg.get('words', [])
        edited_words = edited_text.split()

        karaoke_tokens = []

        if len(orig_words) == len(edited_words) and len(orig_words) > 0:
            for idx, w_text in enumerate(edited_words):
                w_info = orig_words[idx]
                dur_sec = max(0.08, float(w_info['end']) - float(w_info['start']))
                cs = max(5, int(round(dur_sec * 100)))
                karaoke_tokens.append(f"{{\\kf{cs}}}{w_text}")
        else:
            total_dur = max(0.4, seg_end - seg_start)
            total_chars = max(1, sum(len(w) for w in edited_words))
            for w_text in edited_words:
                w_dur = total_dur * (len(w_text) / total_chars)
                cs = max(8, int(round(w_dur * 100)))
                karaoke_tokens.append(f"{{\\kf{cs}}}{w_text}")

        start_str = format_ass_time(max(0.0, seg_start - 0.15))
        end_str = format_ass_time(seg_end + 0.25)
        dialogue_text = " ".join(karaoke_tokens)
        lines.append(f"Dialogue: 0,{start_str},{end_str},Default,,0,0,0,,{dialogue_text}")

    ass_path.write_text("\n".join(lines), encoding="utf-8")


@shared_task
def prepare_karaoke_lyrics(project_id):
    project = KaraokeProject.objects.get(id=project_id)
    project.status = 'PROCESSING'
    project.progress = 5
    project.progress_stage = "Iniciando separación vocal..."
    project.save()

    try:
        input_audio = Path(project.original_audio.path)
        work_dir = Path(settings.MEDIA_ROOT) / 'temp_karaoke' / f'project_{project.id}'
        final_dir = Path(settings.MEDIA_ROOT) / 'karaokes' / f'user_{project.user.id}' / f'project_{project.id}'
        
        work_dir.mkdir(parents=True, exist_ok=True)
        final_dir.mkdir(parents=True, exist_ok=True)

        bin_dir = work_dir / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        ffmpeg_exe = bin_dir / "ffmpeg.exe"
        if not ffmpeg_exe.exists():
            shutil.copy2(imageio_ffmpeg.get_ffmpeg_exe(), ffmpeg_exe)

        env = os.environ.copy()
        env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
        env["PYTHONPATH"] = str(settings.BASE_DIR) + os.pathsep + env.get("PYTHONPATH", "")
        os.environ["PATH"] = env["PATH"]

        update_k_progress(project, 15, "Normalizando pista de audio...")
        clean_wav = work_dir / "input_clean.wav"
        subprocess.run([
            str(ffmpeg_exe), "-y", "-i", str(input_audio),
            "-ar", "44100", "-ac", "2", str(clean_wav)
        ], check=True, capture_output=True, text=True, env=env)

        update_k_progress(project, 35, "Separando voz e instrumental con IA (Demucs)...")
        demucs_cmd = [
            sys.executable, "-m", "demucs",
            "-n", "htdemucs",
            "--two-stems=vocals",
            "-o", str(work_dir),
            str(clean_wav)
        ]
        subprocess.run(demucs_cmd, check=True, capture_output=True, text=True, env=env)

        stems_folder = work_dir / "htdemucs" / "input_clean"
        vocals_wav = stems_folder / "vocals.wav"
        no_vocals_wav = stems_folder / "no_vocals.wav"

        if not vocals_wav.exists() or not no_vocals_wav.exists():
            raise FileNotFoundError("Demucs no generó las pistas vocals.wav y no_vocals.wav.")

        inst_mp3 = final_dir / "instrumental_sin_voz.mp3"
        vocals_mp3 = final_dir / "vocals_guia.mp3"
        subprocess.run([str(ffmpeg_exe), "-y", "-i", str(no_vocals_wav), "-b:a", "320k", str(inst_mp3)], check=True, capture_output=True, text=True, env=env)
        subprocess.run([str(ffmpeg_exe), "-y", "-i", str(vocals_wav), "-b:a", "192k", str(vocals_mp3)], check=True, capture_output=True, text=True, env=env)

        update_k_progress(project, 60, "Analizando melodía vocal para puntuación de afinación...")
        pitch_timeline = extract_vocal_pitch_timeline(str(vocals_wav))

        update_k_progress(project, 78, "Detectando tiempos exactos palabra por palabra (Whisper)...")
        model = whisper.load_model("small")
        lang_arg = None if project.language == 'auto' else project.language
        
        result = model.transcribe(
            str(vocals_wav),
            language=lang_arg,
            word_timestamps=True,
            fp16=False
        )

        structured_segments = []
        plain_lines = []

        for s in result.get('segments', []):
            text = s.get('text', '').strip()
            if not text:
                continue
            words_data = []
            for w in s.get('words', []):
                w_str = w.get('word', '').strip()
                if w_str:
                    words_data.append({
                        'word': w_str,
                        'start': round(float(w.get('start', s['start'])), 3),
                        'end': round(float(w.get('end', s['end'])), 3),
                    })
            structured_segments.append({
                'start': round(float(s['start']), 3),
                'end': round(float(s['end']), 3),
                'text': text,
                'words': words_data
            })
            plain_lines.append(text)

        project.instrumental_audio = os.path.relpath(inst_mp3, settings.MEDIA_ROOT).replace("\\", "/")
        project.vocals_audio = os.path.relpath(vocals_mp3, settings.MEDIA_ROOT).replace("\\", "/")
        project.vocal_pitch_timeline = pitch_timeline
        project.word_segments = structured_segments
        project.lyrics_text = "\n".join(plain_lines)
        project.status = 'REVIEW_LYRICS'
        project.progress = 90
        project.progress_stage = "Letra lista para revisar y personalizar"
        project.save()

        shutil.rmtree(work_dir, ignore_errors=True)

    except subprocess.CalledProcessError as e:
        project.status = 'FAILED'
        project.error_message = f"Error en proceso multimedia: {e.stderr}"
        project.save()
    except Exception as e:
        project.status = 'FAILED'
        project.error_message = str(e)
        project.save()


@shared_task
def render_karaoke_final_video(project_id):
    project = KaraokeProject.objects.get(id=project_id)
    project.status = 'RENDERING'
    project.progress = 20
    project.progress_stage = "Generando subtítulos sincronizados palabra por palabra..."
    project.save()

    try:
        work_dir = Path(settings.MEDIA_ROOT) / 'temp_karaoke_render' / f'project_{project.id}'
        final_dir = Path(settings.MEDIA_ROOT) / 'karaokes' / f'user_{project.user.id}' / f'project_{project.id}'
        work_dir.mkdir(parents=True, exist_ok=True)
        final_dir.mkdir(parents=True, exist_ok=True)

        ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
        inst_mp3_path = Path(project.instrumental_audio.path)

        ass_file = work_dir / "karaoke_sweep.ass"
        build_karaoke_sweep_ass(
            project.word_segments or [],
            project.title,
            project.font_family,
            project.highlight_color,
            ass_file
        )

        update_k_progress(project, 55, "Renderizando video karaoke MP4 con efectos visuales...")
        output_mp4 = final_dir / "karaoke_final.mp4"
        ass_escaped = str(ass_file).replace("\\", "/").replace(":", "\\:")

        wave_hex = project.highlight_color.lstrip('#')
        if len(wave_hex) != 6:
            wave_hex = "00FFFF"

        if project.background_image:
            bg_path = str(Path(project.background_image.path))
            base_inputs = ["-loop", "1", "-i", bg_path, "-i", str(inst_mp3_path)]
            bg_chain = "[0:v]scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,format=yuv420p[bg]"
        else:
            base_inputs = ["-f", "lavfi", "-i", "color=c=0x0f172a:s=1280x720:r=24", "-i", str(inst_mp3_path)]
            bg_chain = "[0:v]format=yuv420p[bg]"

        if project.show_visualizer:
            filter_complex = (
                f"{bg_chain};"
                f"[1:a]showwaves=s=1280x130:mode=cline:rate=24:colors=0x{wave_hex}@0.75[waves];"
                f"[bg][waves]overlay=0:H-140[bgw];"
                f"[bgw]ass='{ass_escaped}'[outv]"
            )
        else:
            filter_complex = f"{bg_chain};[bg]ass='{ass_escaped}'[outv]"

        ffmpeg_cmd = [
            ffmpeg_exe, "-y",
            *base_inputs,
            "-filter_complex", filter_complex,
            "-map", "[outv]",
            "-map", "1:a",
            "-c:v", "libx264",
            "-c:a", "aac",
            "-b:a", "192k",
            "-pix_fmt", "yuv420p",
            "-shortest",
            str(output_mp4)
        ]

        subprocess.run(ffmpeg_cmd, check=True, capture_output=True, text=True)

        project.output_video = os.path.relpath(output_mp4, settings.MEDIA_ROOT).replace("\\", "/")
        project.status = 'COMPLETED'
        project.progress = 100
        project.progress_stage = "¡Video Karaoke listo!"
        project.save()

        shutil.rmtree(work_dir, ignore_errors=True)

    except subprocess.CalledProcessError as e:
        project.status = 'FAILED'
        project.error_message = f"Error al renderizar video: {e.stderr}"
        project.save()
    except Exception as e:
        project.status = 'FAILED'
        project.error_message = str(e)
        project.save()
