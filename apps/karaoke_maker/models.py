import uuid
from django.db import models
from django.conf import settings


def karaoke_upload_path(instance, filename):
    return f"uploads/karaoke/user_{instance.user.id}/{filename}"


def karaoke_bg_path(instance, filename):
    return f"uploads/karaoke_bg/user_{instance.user.id}/{filename}"


def generate_room_code():
    return uuid.uuid4().hex[:8].upper()


class KaraokeProject(models.Model):
    STATUS_CHOICES = [
        ('PENDING', 'En cola'),
        ('PROCESSING', 'Separando voz y transcribiendo...'),
        ('REVIEW_LYRICS', 'Listo para editar letra y estilo'),
        ('RENDERING', 'Renderizando video MP4...'),
        ('COMPLETED', 'Video Karaoke Listo'),
        ('FAILED', 'Error en el procesamiento'),
    ]

    LANGUAGE_CHOICES = [
        ('es', 'Español'),
        ('en', 'Inglés'),
        ('pt', 'Portugués'),
        ('auto', 'Detectar automáticamente'),
    ]

    FONT_CHOICES = [
        ('Arial', 'Arial (Clásica)'),
        ('Impact', 'Impact (Gruesa / Escenario)'),
        ('Verdana', 'Verdana (Moderna / Legible)'),
        ('Georgia', 'Georgia (Elegante / Balada)'),
        ('Courier New', 'Courier New (Retro)'),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='karaoke_projects')
    title = models.CharField(max_length=150, verbose_name="Título de la canción")
    original_audio = models.FileField(upload_to=karaoke_upload_path, verbose_name="Canción Original (MP3/WAV)")
    audio_hash = models.CharField(max_length=64, db_index=True, blank=True, default="")
    background_image = models.ImageField(
        upload_to=karaoke_bg_path,
        null=True,
        blank=True,
        verbose_name="Imagen de fondo (Opcional)"
    )
    language = models.CharField(max_length=10, choices=LANGUAGE_CHOICES, default='es', verbose_name="Idioma de la letra")
    
    instrumental_audio = models.FileField(upload_to='karaokes/audio/', null=True, blank=True)
    vocals_audio = models.FileField(upload_to='karaokes/audio/', null=True, blank=True)
    lyrics_text = models.TextField(blank=True, verbose_name="Letra detectada")
    word_segments = models.JSONField(default=list, blank=True)
    vocal_pitch_timeline = models.JSONField(default=list, blank=True)
    output_video = models.FileField(upload_to='karaokes/videos/', null=True, blank=True)

    cover_audio = models.FileField(upload_to='karaokes/covers/', null=True, blank=True)
    cover_video = models.FileField(upload_to='karaokes/covers/', null=True, blank=True)

    highlight_color = models.CharField(max_length=10, default='#00FFFF', verbose_name="Color de iluminación")
    font_family = models.CharField(max_length=40, choices=FONT_CHOICES, default='Arial', verbose_name="Tipografía")
    show_visualizer = models.BooleanField(default=True, verbose_name="Incluir espectro de ondas animado")
    
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    progress = models.PositiveIntegerField(default=0)
    progress_stage = models.CharField(max_length=120, default="En cola de espera...")
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Karaoke: {self.title} ({self.get_status_display()})"


class PartyRoom(models.Model):
    host = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='party_rooms')
    code = models.CharField(max_length=12, unique=True, default=generate_room_code)
    name = models.CharField(max_length=100, default="Sala Karaoke en Vivo")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} ({self.code})"


class PartyQueueItem(models.Model):
    STATUS_CHOICES = [
        ('QUEUED', 'En cola'),
        ('PLAYING', 'Cantando ahora'),
        ('DONE', 'Finalizada'),
    ]

    room = models.ForeignKey(PartyRoom, on_delete=models.CASCADE, related_name='queue_items')
    project = models.ForeignKey(KaraokeProject, on_delete=models.CASCADE)
    singer_name = models.CharField(max_length=80, verbose_name="Nombre del cantante")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='QUEUED')
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['added_at']

    def __str__(self):
        return f"{self.singer_name} - {self.project.title}"
