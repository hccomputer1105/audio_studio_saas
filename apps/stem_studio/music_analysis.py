import io
import subprocess
from pathlib import Path
import numpy as np
import soundfile as sf
import librosa
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from reportlab.lib import colors

NOTES_SHARP = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
SOLFEGE_NAMES = ['do', 'do#', 're', 're#', 'mi', 'fa', 'fa#', 'sol', 'sol#', 'la', 'la#', 'si']

INSTRUMENT_LABELS = {
    'vocals': 'Voz Principal',
    'piano': 'Piano / Teclados',
    'trumpet': 'Trompeta',
    'trombone': 'Trombón',
    'guitar': 'Guitarra',
    'bass': 'Bajo Eléctrico',
    'drums': 'Batería',
    'other': 'Otros Instrumentos',
}

# Rango de frecuencias (Hz) por instrumento para transcripción precisa de notas
INSTRUMENT_FREQ_RANGES = {
    'trumpet': (220.0, 1100.0),   # Bb3 a C6
    'trombone': (75.0, 480.0),    # E2 a Bb4
    'piano': (110.0, 950.0),
    'guitar': (82.0, 880.0),
    'bass': (40.0, 260.0),
    'vocals': (90.0, 880.0),
    'other': (110.0, 950.0),
}


def build_chord_templates():
    templates = {}
    for i, note in enumerate(NOTES_SHARP):
        maj = np.zeros(12)
        maj[i] = 1.0
        maj[(i + 4) % 12] = 0.8
        maj[(i + 7) % 12] = 0.8
        templates[note] = maj / np.linalg.norm(maj)

        min_vec = np.zeros(12)
        min_vec[i] = 1.0
        min_vec[(i + 3) % 12] = 0.8
        min_vec[(i + 7) % 12] = 0.8
        templates[f"{note}m"] = min_vec / np.linalg.norm(min_vec)
    return templates


CHORD_TEMPLATES = build_chord_templates()


def transpose_chord(chord: str, semitones: int) -> str:
    if not chord or chord in ('-', 'N.C.') or semitones == 0:
        return chord
    is_minor = chord.endswith('m')
    root = chord[:-1] if is_minor else chord
    if root not in NOTES_SHARP:
        return chord
    idx = (NOTES_SHARP.index(root) + semitones) % 12
    new_root = NOTES_SHARP[idx]
    return f"{new_root}m" if is_minor else new_root


def separate_brass_stems(other_wav_path: str, temp_dir: Path, ffmpeg_exe: str) -> dict:
    """
    Aísla componente armónica de la pista 'other' y separa:
    - Trompeta (registro brillante/agudo 480Hz - 4200Hz)
    - Trombón (registro cálido/grave 80Hz - 580Hz)
    """
    y, sr = librosa.load(other_wav_path, sr=44100, mono=False)
    if y.ndim == 1:
        y = np.vstack([y, y])

    # Extraer componente puramente armónica (elimina ataques de percusión residual)
    y_harm_L = librosa.effects.harmonic(y[0], margin=2.5)
    y_harm_R = librosa.effects.harmonic(y[1], margin=2.5)
    harm_wav = temp_dir / "harmonic_clean.wav"
    sf.write(str(harm_wav), np.vstack([y_harm_L, y_harm_R]).T, sr)

    trumpet_wav = temp_dir / "trumpet.wav"
    trombone_wav = temp_dir / "trombone.wav"

    # Trompeta: filtro pasa-banda enfocado en registro y formantes de trompeta
    subprocess.run([
        ffmpeg_exe, "-y", "-i", str(harm_wav),
        "-af", "highpass=f=420,lowpass=f=4500,equalizer=f=1200:t=q:w=1.2:g=4,acompressor=threshold=-20dB:ratio=2.5",
        str(trumpet_wav)
    ], check=True, capture_output=True)

    # Trombón: filtro pasa-banda enfocado en cuerpo y registro grave-medio de trombón
    subprocess.run([
        ffmpeg_exe, "-y", "-i", str(harm_wav),
        "-af", "highpass=f=75,lowpass=f=560,equalizer=f=240:t=q:w=1.1:g=4,acompressor=threshold=-20dB:ratio=2.5",
        str(trombone_wav)
    ], check=True, capture_output=True)

    return {
        'trumpet': trumpet_wav,
        'trombone': trombone_wav,
    }


def analyze_stem_chords(audio_path: str, step_sec: float = 0.5):
    y, sr = librosa.load(audio_path, sr=22050, mono=True)
    if len(y) == 0:
        return [], "C", 120

    tempo, _ = librosa.beat.beat_track(y=y, sr=sr)
    bpm_val = int(round(float(np.atleast_1d(tempo)[0]))) if tempo is not None else 120
    if bpm_val <= 0:
        bpm_val = 120

    hop_length = 512
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=hop_length)
    rms = librosa.feature.rms(y=y, hop_length=hop_length)[0]
    times = librosa.frames_to_time(np.arange(chroma.shape[1]), sr=sr, hop_length=hop_length)

    duration = times[-1] if len(times) > 0 else 0
    timeline = []
    chord_counts = {}

    t = 0.0
    while t <= duration:
        mask = (times >= t) & (times < t + step_sec)
        if np.any(mask):
            avg_energy = float(np.mean(rms[mask]))
            if avg_energy < 0.008:
                detected = "-"
            else:
                vec = np.mean(chroma[:, mask], axis=1)
                norm = np.linalg.norm(vec)
                if norm > 0:
                    vec = vec / norm
                    best_chord = max(CHORD_TEMPLATES.items(), key=lambda item: np.dot(vec, item[1]))[0]
                    detected = best_chord
                    chord_counts[detected] = chord_counts.get(detected, 0) + 1
                else:
                    detected = "-"
        else:
            detected = "-"

        timeline.append({"t": round(t, 2), "chord": detected})
        t += step_sec

    global_key = max(chord_counts.items(), key=lambda x: x[1])[0] if chord_counts else "C"
    return timeline, global_key, bpm_val


def extract_instrument_sheet_notes(audio_path: str, bpm: int, instrument: str, chords_timeline: list) -> list:
    """
    Extrae notas musicales cuantizadas (corchea, negra, blanca) con su altura MIDI,
    nombre en solfeo ('do', 're', 'mi'...) y el acorde vigente en ese instante.
    """
    if instrument == 'drums':
        return []

    y, sr = librosa.load(audio_path, sr=16000, mono=True)
    if len(y) == 0:
        return []

    fmin, fmax = INSTRUMENT_FREQ_RANGES.get(instrument, (90.0, 950.0))
    step_sec = (60.0 / max(60, bpm)) / 2.0  # Cuantización a corchea (1/2 tiempo)

    hop_length = 512
    f0 = librosa.yin(y, fmin=fmin, fmax=fmax, sr=sr, hop_length=hop_length)
    rms = librosa.feature.rms(y=y, hop_length=hop_length)[0]
    times = librosa.frames_to_time(np.arange(len(f0)), sr=sr, hop_length=hop_length)

    duration = min(times[-1] if len(times) > 0 else 0, 180.0)
    raw_steps = []
    t = 0.0
    while t < duration:
        mask = (times >= t) & (times < t + step_sec)
        if np.any(mask):
            energy = float(np.mean(rms[mask]))
            valid = f0[mask]
            valid = valid[(valid >= fmin) & (valid <= fmax)]
            if energy > 0.010 and len(valid) > 0:
                hz = float(np.median(valid))
                midi = int(round(69 + 12 * np.log2(hz / 440.0)))
                raw_steps.append({'t': t, 'midi': midi})
            else:
                raw_steps.append({'t': t, 'midi': None})
        t += step_sec

    # Agrupar corcheas consecutivas de la misma altura en figuras (corchea=1, negra=2, blanca=4)
    notes_list = []
    i = 0
    while i < len(raw_steps):
        curr = raw_steps[i]
        if curr['midi'] is None:
            i += 1
            continue

        span = 1
        while (i + span < len(raw_steps)) and (raw_steps[i + span]['midi'] == curr['midi']) and span < 4:
            span += 1

        if span >= 4:
            dur_type = 'half'      # Blanca (2 tiempos)
            beats = 2.0
        elif span >= 2:
            dur_type = 'quarter'   # Negra (1 tiempo)
            beats = 1.0
        else:
            dur_type = 'eighth'    # Corchea (1/2 tiempo)
            beats = 0.5

        midi_val = curr['midi']
        note_idx = midi_val % 12
        octave = (midi_val // 12) - 1
        chord_here = get_chord_at_time(chords_timeline, curr['t'])

        notes_list.append({
            't': round(curr['t'], 2),
            'midi': midi_val,
            'solfege': SOLFEGE_NAMES[note_idx],
            'scientific': f"{NOTES_SHARP[note_idx]}{octave}",
            'duration': dur_type,
            'beats': beats,
            'chord': chord_here
        })
        i += span

    return notes_list[:160]


def get_chord_at_time(timeline: list, target_time: float) -> str:
    if not timeline:
        return "-"
    best = "-"
    for item in timeline:
        if item["t"] <= target_time:
            best = item["chord"]
        else:
            break
    return best


def midi_to_staff_step(midi_val: int, bass_clef: bool = False) -> int:
    """
    Convierte una nota MIDI a pasos diatónicos sobre el pentagrama.
    Para Clave de Sol: 0 = E4 (primera línea inferior).
    Para Clave de Fa:  0 = G2 (primera línea inferior).
    """
    diatonic_map = [0, 0, 1, 1, 2, 3, 3, 4, 4, 5, 5, 6]  # C, C#, D, D#, E, F, F#, G, G#, A, A#, B
    octave = (midi_val // 12) - 1
    step_in_oct = diatonic_map[midi_val % 12]
    abs_diatonic = octave * 7 + step_in_oct
    ref_diatonic = (2 * 7 + 4) if bass_clef else (4 * 7 + 2)  # G2 vs E4
    return abs_diatonic - ref_diatonic


def draw_staff_system(c: canvas.Canvas, x_start: float, y_bottom_line: float, width: float, bass_clef: bool = False):
    """Dibuja las 5 líneas del pentagrama y el símbolo de clave."""
    line_gap = 6.5
    c.setStrokeColor(colors.HexColor("#334155"))
    c.setLineWidth(0.9)
    for line_idx in range(5):
        y = y_bottom_line + line_idx * line_gap
        c.line(x_start, y, x_start + width, y)

    # Barra inicial y final del sistema
    c.setLineWidth(1.4)
    c.line(x_start, y_bottom_line, x_start, y_bottom_line + 4 * line_gap)
    c.line(x_start + width, y_bottom_line, x_start + width, y_bottom_line + 4 * line_gap)

    # Indicador de Clave (Sol o Fa)
    c.setFillColor(colors.HexColor("#0f172a"))
    c.setFont("Helvetica-Bold", 15)
    c.drawString(x_start + 5, y_bottom_line + 7, "F:" if bass_clef else "G")


def generate_instrument_sheet_pdf(project, instrument: str = 'piano', semitones: int = 0) -> bytes:
    """
    Genera el Cancionero / Partitura del instrumento elegido con:
    - Cuadro superior izquierdo (Ritmo, Tono, Tiempo)
    - Título centrado y Tempo arriba a la derecha
    - Pentagramas con acordes arriba, figuras musicales y solfeo ('do re mi fa sol la si') debajo.
    """
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=letter)
    page_w, page_h = letter

    inst_label = INSTRUMENT_LABELS.get(instrument, instrument.capitalize())
    sounding_key = transpose_chord(project.musical_key or "C", semitones)
    bpm = project.bpm or 120
    bass_clef = instrument in ('trombone', 'bass')

    # --- ENCABEZADO ESTILO CANCIONERO ---
    # 1. Cuadro punteado superior izquierdo (Ritmo / Tono / Tiempo)
    box_x, box_y, box_w, box_h = 42, page_h - 95, 130, 56
    c.setStrokeColor(colors.HexColor("#64748b"))
    c.setDash(2, 2)
    c.rect(box_x, box_y, box_w, box_h, fill=0, stroke=1)
    c.setDash()

    c.setFillColor(colors.HexColor("#334155"))
    c.setFont("Helvetica", 8.5)
    c.drawString(box_x + 8, box_y + 41, f"Instrumento: {inst_label}")
    c.drawString(box_x + 8, box_y + 26, f"Tono: {sounding_key}")
    c.drawString(box_x + 8, box_y + 11, f"Tiempo: {bpm} BPM")

    # 2. Título centrado y subtítulo del instrumento
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 20)
    c.drawCentredString(page_w / 2, page_h - 62, project.title.upper())

    c.setFillColor(colors.HexColor("#475569"))
    c.setFont("Helvetica-Oblique", 12)
    c.drawCentredString(page_w / 2, page_h - 82, f"Partitura y Solfeo — {inst_label}")

    # 3. Tempo y Compás a la derecha
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 10)
    c.drawRightString(page_w - 42, page_h - 62, f"♩ = {bpm}")
    c.setFont("Helvetica", 9.5)
    c.drawRightString(page_w - 42, page_h - 78, "Compás 4/4")

    # Obtener notas del instrumento (o fallback a full/piano)
    all_notes = project.notes_timeline or {}
    notes = all_notes.get(instrument) or all_notes.get('piano') or all_notes.get('vocals') or []

    if not notes:
        c.setFont("Helvetica", 12)
        c.drawCentredString(page_w / 2, page_h - 160, "No se detectaron notas melódicas suficientes en esta pista.")
        c.save()
        return buffer.getvalue()

    # --- RENDERIZADO DE SISTEMAS DE PENTAGRAMAS ---
    margin_x = 42
    staff_w = page_w - 2 * margin_x
    line_gap = 6.5
    step_h = line_gap / 2.0
    notes_per_system = 16
    beats_per_measure = 4.0

    y_cursor = page_h - 155

    for sys_start in range(0, len(notes), notes_per_system):
        if y_cursor < 85:
            c.showPage()
            y_cursor = page_h - 90

        chunk = notes[sys_start:sys_start + notes_per_system]
        draw_staff_system(c, margin_x, y_cursor, staff_w, bass_clef=bass_clef)

        if sys_start == 0:
            c.setFont("Helvetica-Bold", 11)
            c.drawString(margin_x + 22, y_cursor + 14, "4")
            c.drawString(margin_x + 22, y_cursor + 3, "4")

        usable_x_start = margin_x + 42
        usable_w = staff_w - 52
        slot_w = usable_w / notes_per_system

        acc_beats = 0.0
        last_shown_chord = ""

        for idx, n_obj in enumerate(chunk):
            nx = usable_x_start + idx * slot_w + (slot_w * 0.4)
            midi_transposed = n_obj['midi'] + semitones
            note_idx = midi_transposed % 12
            solfege_lbl = SOLFEGE_NAMES[note_idx]

            step = midi_to_staff_step(midi_transposed, bass_clef=bass_clef)
            # Limitar visualmente dentro de ±2 líneas adicionales para lectura limpia
            step = max(-4, min(12, step))
            ny = y_cursor + step * step_h

            # Acorde arriba del pentagrama si cambia
            raw_ch = n_obj.get('chord', '-')
            trans_ch = transpose_chord(raw_ch, semitones)
            if trans_ch and trans_ch != '-' and trans_ch != last_shown_chord:
                c.setFillColor(colors.HexColor("#0284c7"))
                c.setFont("Helvetica-Bold", 10)
                c.drawCentredString(nx, y_cursor + 4 * line_gap + 14, trans_ch)
                last_shown_chord = trans_ch

            # Líneas adicionales (ej. Do central)
            if step <= -2:
                c.setStrokeColor(colors.black)
                c.setLineWidth(0.8)
                c.line(nx - 6, y_cursor - line_gap, nx + 6, y_cursor - line_gap)
            elif step >= 10:
                c.setStrokeColor(colors.black)
                c.setLineWidth(0.8)
                c.line(nx - 6, y_cursor + 5 * line_gap, nx + 6, y_cursor + 5 * line_gap)

            # Cabeza de la nota (blanca hueca vs negra/corchea rellena)
            dur = n_obj.get('duration', 'quarter')
            c.setStrokeColor(colors.black)
            c.setLineWidth(1.1)
            if dur == 'half':
                c.setFillColor(colors.white)
                c.ellipse(nx - 3.8, ny - 2.6, nx + 3.8, ny + 2.6, stroke=1, fill=1)
            else:
                c.setFillColor(colors.black)
                c.ellipse(nx - 3.8, ny - 2.6, nx + 3.8, ny + 2.6, stroke=1, fill=1)

            # Plica vertical
            stem_up = step < 4
            stem_len = 19
            if stem_up:
                c.line(nx + 3.5, ny, nx + 3.5, ny + stem_len)
                if dur == 'eighth':
                    c.line(nx + 3.5, ny + stem_len, nx + 8.5, ny + stem_len - 5)
            else:
                c.line(nx - 3.5, ny, nx - 3.5, ny - stem_len)
                if dur == 'eighth':
                    c.line(nx - 3.5, ny - stem_len, nx + 1.5, ny - stem_len + 5)

            # Nombre de la nota en solfeo debajo del pentagrama ('do', 're', 'mi', 'sol'...)
            c.setFillColor(colors.HexColor("#1e293b"))
            c.setFont("Helvetica", 8.5)
            c.drawCentredString(nx, y_cursor - 18, solfege_lbl)

            # Barra divisoria de compás cada 4 tiempos
            acc_beats += float(n_obj.get('beats', 1.0))
            if acc_beats >= beats_per_measure and idx < len(chunk) - 1:
                bar_x = nx + slot_w * 0.55
                c.setStrokeColor(colors.HexColor("#475569"))
                c.setLineWidth(1.0)
                c.line(bar_x, y_cursor, bar_x, y_cursor + 4 * line_gap)
                acc_beats = 0.0

        y_cursor -= 82

    c.save()
    pdf_bytes = buffer.getvalue()
    buffer.close()
    return pdf_bytes
