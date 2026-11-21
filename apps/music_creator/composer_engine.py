import numpy as np
import soundfile as sf
from pathlib import Path

NOTES_SHARP = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']

GENRE_CONFIGS = {
    'pop_rock': {
        'bpm': 118,
        'progression_major': [0, 7, 9, 5],   # I - V - vi - IV
        'progression_minor': [0, 8, 3, 10],  # i - VI - III - VII
        'rhythm': 'pop_rock',
    },
    'acoustic_ballad': {
        'bpm': 76,
        'progression_major': [0, 9, 5, 7],   # I - vi - IV - V
        'progression_minor': [0, 5, 10, 3],  # i - iv - VII - III
        'rhythm': 'ballad',
    },
    'urban_reggaeton': {
        'bpm': 94,
        'progression_major': [9, 5, 0, 7],   # vi - IV - I - V
        'progression_minor': [0, 8, 10, 7],  # i - VI - VII - V
        'rhythm': 'reggaeton',
    },
    'latin_salsa': {
        'bpm': 105,
        'progression_major': [0, 5, 7, 5],   # I - IV - V - IV
        'progression_minor': [0, 5, 7, 0],   # i - iv - V - i
        'rhythm': 'salsa',
    },
    'synthwave_edm': {
        'bpm': 126,
        'progression_major': [9, 5, 0, 7],
        'progression_minor': [0, 8, 3, 10],
        'rhythm': 'edm',
    },
    'lofi_rnb': {
        'bpm': 85,
        'progression_major': [5, 4, 9, 0],   # IV - iii - vi - I
        'progression_minor': [0, 5, 3, 7],   # i - iv - III - V
        'rhythm': 'lofi',
    },
}


def midi_to_freq(midi_note: int) -> float:
    return 440.0 * (2.0 ** ((midi_note - 69) / 12.0))


def get_key_chords(musical_key: str, genre: str) -> list:
    is_minor = musical_key.endswith('m')
    root_name = musical_key[:-1] if is_minor else musical_key
    root_idx = NOTES_SHARP.index(root_name) if root_name in NOTES_SHARP else 0

    cfg = GENRE_CONFIGS.get(genre, GENRE_CONFIGS['pop_rock'])
    offsets = cfg['progression_minor'] if is_minor else cfg['progression_major']

    chords = []
    for off in offsets:
        note_idx = (root_idx + off) % 12
        # Determinar calidad mayor/menor del grado
        if is_minor:
            minor_degrees = {0, 5, 7}
            ch_minor = off in minor_degrees
        else:
            minor_degrees = {2, 4, 9}
            ch_minor = off in minor_degrees

        ch_name = f"{NOTES_SHARP[note_idx]}m" if ch_minor else NOTES_SHARP[note_idx]
        root_midi = 48 + note_idx  # Octava 3
        third = 3 if ch_minor else 4
        chord_midis = [root_midi, root_midi + third, root_midi + 7]
        chords.append({
            'name': ch_name,
            'root_midi': root_midi - 12,  # Bajo en octava 2
            'midis': chord_midis,
            'is_minor': ch_minor
        })
    return chords


def generate_lyrics_from_idea(idea: str, genre: str, musical_key: str) -> str:
    """Genera una estructura completa de canción con acordes sugeridos a partir de una idea."""
    clean_idea = idea.strip() if idea.strip() else "un nuevo comienzo bajo las estrellas"
    chords = get_key_chords(musical_key, genre)
    c1, c2, c3, c4 = [c['name'] for c in chords]

    return f"""[Intro - {c1} | {c2} | {c3} | {c4}]

[Estrofa 1]
({c1}) Todo empezó pensando en {clean_idea},
({c2}) buscando respuestas en cada canción,
({c3}) el tiempo nos marca una nueva salida,
({c4}) siguiendo el latido de este corazón.

[Pre-Coro]
({c3}) Y aunque la noche parezca callar,
({c4}) nuestra melodía vuelve a brillar.

[Coro]
({c1}) Canta conmigo que el mundo nos oye,
({c2}) sobre las notas de {clean_idea},
({c3}) sube el volumen y deja que fluya,
({c4}) esta historia apenas empieza hoy.

[Estrofa 2]
({c1}) Cada acorde guarda lo que siento aquí,
({c2}) entre luces, ritmo y pura verdad,
({c3}) no hay distancia que nos pueda detener,
({c4}) cuando la música nos vuelve a unir.

[Puente]
({c2}) Respira profundo, siente el compás,
({c4}) un paso adelante, sin mirar atrás.

[Coro Final]
({c1}) Canta conmigo que el mundo nos oye,
({c2}) sobre las notas de {clean_idea},
({c3}) sube el volumen y deja que fluya,
({c4}) esta historia apenas empieza hoy."""


def synth_kick(sr: int, duration: float = 0.28) -> np.ndarray:
    t = np.linspace(0, duration, int(sr * duration), endpoint=False)
    freq = 145 * np.exp(-t * 24) + 42
    phase = 2 * np.pi * np.cumsum(freq) / sr
    env = np.exp(-t * 14)
    return 0.85 * np.sin(phase) * env


def synth_snare(sr: int, duration: float = 0.22) -> np.ndarray:
    n = int(sr * duration)
    t = np.linspace(0, duration, n, endpoint=False)
    rng = np.random.default_rng(42)
    noise = rng.normal(0, 1, n)
    tone = np.sin(2 * np.pi * 185 * t) * np.exp(-t * 22)
    env = np.exp(-t * 18)
    return 0.55 * (0.7 * noise + 0.3 * tone) * env


def synth_hihat(sr: int, duration: float = 0.08) -> np.ndarray:
    n = int(sr * duration)
    t = np.linspace(0, duration, n, endpoint=False)
    rng = np.random.default_rng(99)
    noise = rng.normal(0, 1, n)
    # Filtro pasa-altos simple por diferencia
    hp = np.diff(noise, prepend=0)
    env = np.exp(-t * 55)
    return 0.28 * hp * env


def synth_piano_chord(midis: list, duration: float, sr: int, arpeggiate: bool = False) -> np.ndarray:
    n = int(sr * duration)
    t = np.linspace(0, duration, n, endpoint=False)
    out = np.zeros(n)

    for idx, m in enumerate(midis):
        freq = midi_to_freq(m)
        delay_samples = int(idx * 0.08 * sr) if arpeggiate else 0
        if delay_samples >= n:
            continue
        t_note = t[:n - delay_samples]
        # Onda cálida con fundamental + octava suave + quinta
        wave = (
            0.65 * np.sin(2 * np.pi * freq * t_note) +
            0.22 * np.sin(2 * np.pi * (freq * 2) * t_note) +
            0.08 * np.sin(2 * np.pi * (freq * 3) * t_note)
        )
        attack = np.minimum(1.0, t_note / 0.025)
        decay = np.exp(-t_note * 1.4)
        out[delay_samples:] += wave * attack * decay

    return 0.32 * out


def synth_bass_note(midi_note: int, duration: float, sr: int) -> np.ndarray:
    n = int(sr * duration)
    t = np.linspace(0, duration, n, endpoint=False)
    freq = midi_to_freq(midi_note)
    wave = 0.75 * np.sin(2 * np.pi * freq * t) + 0.25 * np.tanh(1.8 * np.sin(2 * np.pi * freq * t))
    attack = np.minimum(1.0, t / 0.015)
    decay = np.exp(-t * 2.2)
    return 0.55 * wave * attack * decay


def synth_melody_note(midi_note: int, duration: float, sr: int) -> np.ndarray:
    n = int(sr * duration)
    t = np.linspace(0, duration, n, endpoint=False)
    freq = midi_to_freq(midi_note + 12)
    vibrato = 1.0 + 0.004 * np.sin(2 * np.pi * 5.5 * t)
    wave = 0.7 * np.sin(2 * np.pi * freq * vibrato * t) + 0.2 * np.sin(2 * np.pi * freq * 2 * t)
    attack = np.minimum(1.0, t / 0.04)
    release = np.minimum(1.0, (duration - t) / 0.05)
    return 0.28 * wave * attack * np.maximum(0, release)


def synthesize_song_tracks(
    out_dir: Path,
    musical_key: str,
    genre: str,
    bars: int = 16,
    sr: int = 44100
) -> dict:
    """
    Genera 4 stems WAV (drums, bass, chords, melody) de 16 compases en la tonalidad y género elegidos.
    """
    cfg = GENRE_CONFIGS.get(genre, GENRE_CONFIGS['pop_rock'])
    bpm = cfg['bpm']
    rhythm = cfg['rhythm']
    chords = get_key_chords(musical_key, genre)

    beat_sec = 60.0 / bpm
    bar_sec = beat_sec * 4
    total_sec = bar_sec * bars
    total_samples = int(total_sec * sr)

    drums_buf = np.zeros(total_samples)
    bass_buf = np.zeros(total_samples)
    chords_buf = np.zeros(total_samples)
    melody_buf = np.zeros(total_samples)

    kick = synth_kick(sr)
    snare = synth_snare(sr)
    hihat = synth_hihat(sr)

    def place(buf, sample_arr, start_sec):
        idx = int(start_sec * sr)
        if idx < 0 or idx >= len(buf):
            return
        end = min(len(buf), idx + len(sample_arr))
        buf[idx:end] += sample_arr[:end - idx]

    for bar in range(bars):
        chord = chords[bar % len(chords)]
        bar_start = bar * bar_sec

        # 1. Patrón de Batería / Percusión según Género
        if rhythm == 'reggaeton':
            # Dembow clásico: Kick en 1, 2, 3, 4; Snare en 1.75 y 3.75
            for b in range(4):
                place(drums_buf, kick, bar_start + b * beat_sec)
            place(drums_buf, snare, bar_start + 0.75 * beat_sec)
            place(drums_buf, snare, bar_start + 1.50 * beat_sec)
            place(drums_buf, snare, bar_start + 2.75 * beat_sec)
            place(drums_buf, snare, bar_start + 3.50 * beat_sec)
        elif rhythm == 'salsa':
            # Clave + Tumbao rítmico
            for sub in [0.0, 0.75, 1.5, 2.5, 3.0]:
                place(drums_buf, kick, bar_start + sub * beat_sec)
            for sub in [1.0, 2.0, 3.0, 3.5]:
                place(drums_buf, snare, bar_start + sub * beat_sec)
            for eighth in range(8):
                place(drums_buf, hihat, bar_start + eighth * 0.5 * beat_sec)
        elif rhythm == 'edm':
            # Four-on-the-floor + Offbeat Hi-Hat
            for b in range(4):
                place(drums_buf, kick, bar_start + b * beat_sec)
                place(drums_buf, hihat, bar_start + (b + 0.5) * beat_sec)
            place(drums_buf, snare, bar_start + 1.0 * beat_sec)
            place(drums_buf, snare, bar_start + 3.0 * beat_sec)
        elif rhythm == 'ballad':
            place(drums_buf, kick, bar_start + 0.0)
            place(drums_buf, kick, bar_start + 2.5 * beat_sec)
            place(drums_buf, snare, bar_start + 2.0 * beat_sec)
            for b in range(4):
                place(drums_buf, hihat, bar_start + b * beat_sec)
        else:
            # Pop/Rock & Lo-Fi
            place(drums_buf, kick, bar_start + 0.0)
            place(drums_buf, kick, bar_start + 2.5 * beat_sec)
            place(drums_buf, snare, bar_start + 1.0 * beat_sec)
            place(drums_buf, snare, bar_start + 3.0 * beat_sec)
            for eighth in range(8):
                place(drums_buf, hihat, bar_start + eighth * 0.5 * beat_sec)

        # 2. Bajo
        root_m = chord['root_midi']
        fifth_m = root_m + 7
        place(bass_buf, synth_bass_note(root_m, beat_sec * 1.4, sr), bar_start)
        place(bass_buf, synth_bass_note(fifth_m, beat_sec * 0.9, sr), bar_start + 1.5 * beat_sec)
        place(bass_buf, synth_bass_note(root_m, beat_sec * 1.4, sr), bar_start + 2.5 * beat_sec)

        # 3. Acordes (Piano/Pad/Guitarra)
        is_arp = rhythm in ('ballad', 'lofi')
        if rhythm in ('reggaeton', 'salsa'):
            # Golpes rítmicos sincopados
            place(chords_buf, synth_piano_chord(chord['midis'], beat_sec * 0.8, sr), bar_start + 0.5 * beat_sec)
            place(chords_buf, synth_piano_chord(chord['midis'], beat_sec * 0.8, sr), bar_start + 2.5 * beat_sec)
        else:
            place(chords_buf, synth_piano_chord(chord['midis'], bar_sec * 0.95, sr, arpeggiate=is_arp), bar_start)

        # 4. Melodía Guía sobre las notas del acorde
        m_notes = chord['midis']
        melody_pattern = [m_notes[0], m_notes[1], m_notes[2], m_notes[1]]
        for step_idx, m_note in enumerate(melody_pattern):
            place(melody_buf, synth_melody_note(m_note, beat_sec * 0.85, sr), bar_start + step_idx * beat_sec)

    # Normalizar suavemente para evitar clipping
    for buf in (drums_buf, bass_buf, chords_buf, melody_buf):
        peak = np.max(np.abs(buf))
        if peak > 0.95:
            buf *= (0.92 / peak)

    paths = {}
    for name, buf in [('drums', drums_buf), ('bass', bass_buf), ('chords', chords_buf), ('melody', melody_buf)]:
        wav_p = out_dir / f"{name}.wav"
        sf.write(str(wav_p), buf, sr)
        paths[name] = wav_p

    return {
        'bpm': bpm,
        'paths': paths,
        'chords_list': [c['name'] for c in chords]
    }
