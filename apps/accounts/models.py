from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone


class User(AbstractUser):
    is_owner = models.BooleanField(
        default=False,
        verbose_name="Dueño / Administrador Principal"
    )

    def __str__(self):
        return self.username


class Role(models.Model):
    name = models.CharField(max_length=60, unique=True, verbose_name="Nombre del Rol")
    description = models.TextField(blank=True, verbose_name="Descripción")
    can_access_stem_studio = models.BooleanField(
        default=False,
        verbose_name="Acceso a Separador/Editor de Instrumentos"
    )
    can_access_karaoke = models.BooleanField(
        default=False,
        verbose_name="Acceso a Creador de Karaoke"
    )
    can_access_music_creator = models.BooleanField(
        default=True,
        verbose_name="Acceso a Compositor y Productor Musical"
    )
    max_file_size_mb = models.PositiveIntegerField(default=50, verbose_name="Tamaño máx. archivo (MB)")
    monthly_song_limit = models.PositiveIntegerField(default=10, verbose_name="Límite mensual de canciones")

    def __str__(self):
        return self.name


class UserProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profile')
    role = models.ForeignKey(Role, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Rol Asignado")

    def has_module_access(self, module_key: str) -> bool:
        if self.user.is_owner or self.user.is_superuser:
            return True
        if not self.role:
            return False
        permissions_map = {
            'stem_studio': self.role.can_access_stem_studio,
            'karaoke': self.role.can_access_karaoke,
            'music_creator': self.role.can_access_music_creator,
        }
        return permissions_map.get(module_key, False)

    def get_monthly_usage(self) -> dict:
        from apps.stem_studio.models import AudioProject
        from apps.karaoke_maker.models import KaraokeProject
        from apps.music_creator.models import ComposedSong

        now = timezone.now()
        stems_used = AudioProject.objects.filter(
            user=self.user, created_at__year=now.year, created_at__month=now.month
        ).count()
        karaokes_used = KaraokeProject.objects.filter(
            user=self.user, created_at__year=now.year, created_at__month=now.month
        ).count()
        composed_used = ComposedSong.objects.filter(
            user=self.user, created_at__year=now.year, created_at__month=now.month
        ).count()

        used = stems_used + karaokes_used + composed_used
        is_unlimited = self.user.is_owner or self.user.is_superuser
        limit = 999999 if is_unlimited else (self.role.monthly_song_limit if self.role else 0)
        remaining = max(0, limit - used)
        percent = 0 if is_unlimited or limit == 0 else min(100, int((used / limit) * 100))

        return {
            'used': used,
            'limit': 'Ilimitado' if is_unlimited else limit,
            'remaining': 'Ilimitado' if is_unlimited else remaining,
            'percent': percent,
            'can_create': is_unlimited or (used < limit),
        }

    def __str__(self):
        role_name = self.role.name if self.role else "Sin Rol"
        return f"{self.user.username} ({role_name})"


@receiver(post_save, sender=User)
def create_or_save_user_profile(sender, instance, created, **kwargs):
    if created:
        UserProfile.objects.create(user=instance)
    else:
        instance.profile.save()
