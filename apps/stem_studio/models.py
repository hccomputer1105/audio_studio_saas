from django.db import models
from django.conf import settings


def upload_audio_path(instance, filename):
    return f"uploads/user_{instance.user.id}/{filename}"


project_upload_path = upload_audio_path


class AudioProject(models.Model):
    STATUS_CHOICES = [
        ('PENDING', 'Pendiente en cola'),
        ('PROCESSING', 'Procesando'),
        ('COMPLETED', 'Completado'),
        ('FAILED', 'Error en el procesamiento'),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='audio_projects')
    title = models.CharField(max_length=150, verbose_name="Nombre de la canción")
    original_file = models.FileField(upload_to=upload_audio_path, verbose_name="Archivo de Audio")
    audio_hash = models.CharField(max_length=64, db_index=True, blank=True, default="")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    progress = models.PositiveIntegerField(default=0)
    progress_stage = models.CharField(max_length=120, default="En cola de espera...")
    error_message = models.TextField(blank=True)

    musical_key = models.CharField(max_length=40, blank=True, default="", verbose_name="Tonalidad")
    bpm = models.PositiveIntegerField(null=True, blank=True, verbose_name="BPM")
    chords_timeline = models.JSONField(default=dict, blank=True)
    notes_timeline = models.JSONField(default=dict, blank=True)
    lyrics_chords_data = models.JSONField(default=list, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.title} ({self.get_status_display()})"


class StemTrack(models.Model):
    INSTRUMENT_CHOICES = [
        ('vocals', 'Voz (Vocals)'),
        ('piano', 'Piano / Teclados'),
        ('trumpet', 'Trompeta (Brass Agudo)'),
        ('trombone', 'Trombón (Brass Grave)'),
        ('guitar', 'Guitarra (Guitar)'),
        ('bass', 'Bajo (Bass)'),
        ('drums', 'Batería (Drums)'),
        ('other', 'Otros / Ensamble'),
    ]

    project = models.ForeignKey(AudioProject, on_delete=models.CASCADE, related_name='stems')
    instrument = models.CharField(max_length=20, choices=INSTRUMENT_CHOICES)
    audio_file = models.FileField(upload_to='stems/')

    def __str__(self):
        return f"{self.project.title} - {self.get_instrument_display()}"
