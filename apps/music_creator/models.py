from django.db import models
from django.conf import settings


def vocal_idea_upload_path(instance, filename):
    return f"uploads/composer_vocals/user_{instance.user.id}/{filename}"


class ComposedSong(models.Model):
    GENRE_CHOICES = [
        ('pop_rock', 'Pop / Rock Moderno (118 BPM)'),
        ('acoustic_ballad', 'Balada Acústica / Piano (76 BPM)'),
        ('urban_reggaeton', 'Urbano / Reggaetón (94 BPM)'),
        ('latin_salsa', 'Salsa / Tropical Latino (105 BPM)'),
        ('synthwave_edm', 'Electrónica / Synthwave (126 BPM)'),
        ('lofi_rnb', 'Lo-Fi / R&B Soul (85 BPM)'),
    ]

    KEY_CHOICES = [
        ('C', 'Do Mayor (C)'),
        ('Cm', 'Do Menor (Cm)'),
        ('D', 'Re Mayor (D)'),
        ('Dm', 'Re Menor (Dm)'),
        ('E', 'Mi Mayor (E)'),
        ('Em', 'Mi Menor (Em)'),
        ('F', 'Fa Mayor (F)'),
        ('Fm', 'Fa Menor (Fm)'),
        ('G', 'Sol Mayor (G)'),
        ('Gm', 'Sol Menor (Gm)'),
        ('A', 'La Mayor (A)'),
        ('Am', 'La Menor (Am)'),
        ('B', 'Si Mayor (B)'),
        ('Bm', 'Si Menor (Bm)'),
    ]

    STATUS_CHOICES = [
        ('PENDING', 'En cola'),
        ('PROCESSING', 'Componiendo arreglos e instrumentos...'),
        ('COMPLETED', 'Canción Lista'),
        ('FAILED', 'Error en la generación'),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='composed_songs')
    title = models.CharField(max_length=150, verbose_name="Título de la canción")
    idea_prompt = models.TextField(blank=True, verbose_name="Idea o temática")
    lyrics = models.TextField(verbose_name="Letra de la canción")
    musical_key = models.CharField(max_length=10, choices=KEY_CHOICES, default='Am', verbose_name="Tonalidad")
    genre = models.CharField(max_length=30, choices=GENRE_CHOICES, default='pop_rock', verbose_name="Género Musical")
    bpm = models.PositiveIntegerField(default=118)

    # Instrumentos seleccionados por el usuario
    include_drums = models.BooleanField(default=True)
    include_bass = models.BooleanField(default=True)
    include_chords = models.BooleanField(default=True)
    include_melody = models.BooleanField(default=True)

    # Toma vocal opcional grabada por el usuario al crear
    user_vocal_track = models.FileField(upload_to=vocal_idea_upload_path, null=True, blank=True)

    # Pistas generadas
    full_mix_audio = models.FileField(upload_to='composed/mixes/', null=True, blank=True)
    drums_stem = models.FileField(upload_to='composed/stems/', null=True, blank=True)
    bass_stem = models.FileField(upload_to='composed/stems/', null=True, blank=True)
    chords_stem = models.FileField(upload_to='composed/stems/', null=True, blank=True)
    melody_stem = models.FileField(upload_to='composed/stems/', null=True, blank=True)

    chord_progression = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    progress = models.PositiveIntegerField(default=0)
    progress_stage = models.CharField(max_length=120, default="En cola de producción...")
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.title} - {self.get_genre_display()} ({self.musical_key})"
