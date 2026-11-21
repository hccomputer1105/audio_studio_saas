import io
import numpy as np
import librosa
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from reportlab.lib import colors

NOTES_SHARP = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']


def build_chord_templates():
    """Crea plantillas armónicas de 24 acordes (12 mayores y 12 menores)."""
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
    """Transpone un acorde (ej. 'Am', 'F#', 'C') N semitonos."""
    if not chord or chord in ('-', 'N.C.') or semitones == 0:
        return chord

    is_minor = chord.endswith('m')
    root = chord[:-1] if is_minor else chord

    if root not in NOTES_SHARP:
        return chord

    idx = (NOTES_SHARP.index(root) + semitones) % 12
    new_root = NOTES_SHARP[idx]
    return f"{new_root}m" if is_minor else new_root


def analyze_stem_chords(audio_path: str, step_sec: float = 0.5):
    y, sr = librosa.load(audio_path, sr=22050, mono=True)
    if len(y) == 0:
        return [], "Desconocida", 120

    tempo, _ = librosa.beat.beat_track(y=y, sr=sr)
    bpm_val = int(round(float(np.atleast_1d(tempo)[0]))) if tempo is not None else 120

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


def generate_chord_sheet_pdf(project, semitones: int = 0, capo: int = 0) -> bytes:
    """Genera un PDF profesional con la letra y los acordes encima (con soporte de tono y capo)."""
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter

    sounding_key = transpose_chord(project.musical_key, semitones)
    guitar_shape_key = transpose_chord(sounding_key, -capo)

    transpose_label = f" ({semitones:+d} st)" if semitones != 0 else ""
    capo_label = f"   |   Capo Traste {capo} (Posturas de {guitar_shape_key})" if capo > 0 else ""

    # Encabezado
    c.setFillColor(colors.HexColor("#111827"))
    c.rect(0, height - 95, width, 95, fill=1, stroke=0)

    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 18)
    c.drawString(45, height - 42, f"{project.title}")

    c.setFillColor(colors.HexColor("#38bdf8"))
    c.setFont("Helvetica-Bold", 10)
    c.drawString(
        45,
        height - 68,
        f"Tono Real: {sounding_key}{transpose_label}{capo_label}   |   {project.bpm or 120} BPM"
    )

    y = height - 130
    c.setFillColor(colors.black)

    lines_data = project.lyrics_chords_data or []
    if not lines_data:
        c.setFont("Helvetica", 12)
        c.drawString(45, y, "No se detectó letra cantada en esta pista.")
    else:
        for line in lines_data:
            if y < 70:
                c.showPage()
                y = height - 60

            lyric_text = line.get("text", "").strip()
            chords_in_line = line.get("chords", [])

            chord_line_chars = [" "] * max(len(lyric_text) + 12, 65)
            for ch_item in chords_in_line:
                pos = min(ch_item.get("pos", 0), len(chord_line_chars) - 8)
                sounding_ch = transpose_chord(ch_item.get("chord", ""), semitones)
                if sounding_ch and sounding_ch != "-":
                    if capo > 0:
                        shape_ch = transpose_chord(sounding_ch, -capo)
                        display_ch = f"{shape_ch}({sounding_ch})" if shape_ch != sounding_ch else sounding_ch
                    else:
                        display_ch = sounding_ch

                    for idx, char in enumerate(display_ch):
                        if pos + idx < len(chord_line_chars):
                            chord_line_chars[pos + idx] = char

            chord_str = "".join(chord_line_chars).rstrip()

            if chord_str.strip():
                c.setFillColor(colors.HexColor("#0284c7"))
                c.setFont("Courier-Bold", 11)
                c.drawString(45, y, chord_str)
                y -= 15

            c.setFillColor(colors.HexColor("#1f2937"))
            c.setFont("Courier", 11)
            c.drawString(45, y, lyric_text)
            y -= 24

    c.save()
    pdf_bytes = buffer.getvalue()
    buffer.close()
    return pdf_bytes
