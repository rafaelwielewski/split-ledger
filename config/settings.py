import os
from pathlib import Path

from django.core.management.utils import get_random_secret_key

BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = os.environ.get('DJANGO_DEBUG') == '1'
# Nothing here is signed with this key (no sessions, no cookies), so a random one per process is a safe default.
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY') or get_random_secret_key()
ALLOWED_HOSTS = os.environ.get('DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',')

ROOT_URLCONF = 'config.urls'
INSTALLED_APPS = ['rest_framework', 'app']
MIDDLEWARE = ['django.middleware.common.CommonMiddleware']  # enforces ALLOWED_HOSTS
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
USE_TZ = True

# Defaults match compose.yaml.
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'HOST': os.environ.get('DB_HOST', '127.0.0.1'),
        'PORT': os.environ.get('DB_PORT', '55432'),
        'NAME': os.environ.get('DB_NAME', 'split'),
        'USER': os.environ.get('DB_USER', 'split'),
        'PASSWORD': os.environ.get('DB_PASSWORD', 'split'),
    }
}

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [],
    'DEFAULT_PERMISSION_CLASSES': [],
    'UNAUTHENTICATED_USER': None,
    'DEFAULT_RENDERER_CLASSES': ['rest_framework.renderers.JSONRenderer'],
    'DEFAULT_PARSER_CLASSES': ['app.api.parsers.StrictJSONParser'],
    'EXCEPTION_HANDLER': 'app.api.errors.exception_handler',
}

# Without this, Django only prints tracebacks when DEBUG is on.
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {'console': {'class': 'logging.StreamHandler'}},
    'loggers': {'django.request': {'handlers': ['console'], 'level': 'ERROR', 'propagate': False}},
}

FEES_FILE = BASE_DIR / 'fees.toml'
WEBHOOK_URL = os.environ.get('WEBHOOK_URL', '')
WEBHOOK_SECRET = os.environ.get('WEBHOOK_SECRET', '')
