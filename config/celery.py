import os
import sys
from pathlib import Path
from celery import Celery

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

app = Celery(
    'audio_studio_saas',
    include=['apps.stem_studio.tasks', 'apps.karaoke_maker.tasks']
)
app.config_from_object('django.conf:settings', namespace='CELERY')