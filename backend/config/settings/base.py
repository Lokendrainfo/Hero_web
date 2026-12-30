import os
from pathlib import Path
from datetime import timedelta
import dotenv

BASE_DIR = Path(__file__).resolve().parent.parent.parent
dotenv.load_dotenv(BASE_DIR / '.env')
dotenv.load_dotenv(BASE_DIR.parent / '.env')

SECRET_KEY = os.environ.get('SECRET_KEY', 'hero-web-default-secret-key')
DEBUG = os.environ.get('DEBUG', 'True') == 'True'
raw_hosts = os.environ.get('ALLOWED_HOSTS', '*').split(',')
ALLOWED_HOSTS = [h.strip() for h in raw_hosts if h.strip()]
if '*' not in ALLOWED_HOSTS:
    for host in ['hero.pramaanu.co.in', '.pramaanu.co.in', 'localhost', '127.0.0.1', '0.0.0.0']:
        if host not in ALLOWED_HOSTS:
            ALLOWED_HOSTS.append(host)

# HTTPS & Reverse Proxy Settings
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
USE_X_FORWARDED_HOST = True
USE_X_FORWARDED_PORT = True

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    
    # Third party apps
    'rest_framework',
    'rest_framework_simplejwt',
    'rest_framework_simplejwt.token_blacklist',
    'corsheaders',
    'django_filters',
    'channels',
    
    # Local apps
    'apps.common',
    'apps.vendors',
    'apps.roles',
    'apps.authentication',
    'apps.users',
    'apps.machines',
    'apps.tracking',
    'apps.fuel',
    'apps.refuel',
    'apps.expenses',
    'apps.attendance',
    'apps.maintenance',
    'apps.breakdown',
    'apps.stock',
    'apps.tasks',
    'apps.team',
    'apps.alerts',
    'apps.notifications',
    'apps.dashboard',
    'apps.reports',
    'apps.report_scheduler',
    'apps.integrations',
    'apps.machine_shift',
    'apps.planner',
    'apps.reimbursements',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.middleware.gzip.GZipMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'apps.common.middleware.VendorIsolationMiddleware',
]

ROOT_URLCONF = 'config.urls'
ASGI_APPLICATION = 'config.asgi.application'
WSGI_APPLICATION = 'config.wsgi.application'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

AUTH_USER_MODEL = 'authentication.User'

import urllib.parse as urlparse

DB_MODE = (os.environ.get('DB') or os.environ.get('db') or '').strip().lower()
DATABASE_URL = os.environ.get('DATABASE_URL', 'postgresql://postgres:admin123@127.0.0.1:5432/hero_db')
USE_SQLITE = DB_MODE in ('local', 'sqlite') or DATABASE_URL.startswith('sqlite')

if USE_SQLITE:
    sqlite_name = BASE_DIR / 'db.sqlite3'
    if DATABASE_URL.startswith('sqlite'):
        parsed = urlparse.urlparse(DATABASE_URL)
        if parsed.path and parsed.path not in ('/', ':memory:'):
            sqlite_name = parsed.path
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': sqlite_name,
        }
    }
elif DATABASE_URL.startswith('postgres'):
    url = urlparse.urlparse(DATABASE_URL)
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': url.path[1:] or 'hero_db',
            'USER': url.username or 'postgres',
            'PASSWORD': url.password or 'admin123',
            'HOST': url.hostname or '127.0.0.1',
            'PORT': str(url.port or 5432),
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.environ.get('POSTGRES_DB', 'hero_db'),
            'USER': os.environ.get('POSTGRES_USER', 'postgres'),
            'PASSWORD': os.environ.get('POSTGRES_PASSWORD', 'admin123'),
            'HOST': os.environ.get('POSTGRES_HOST', '127.0.0.1'),
            'PORT': os.environ.get('POSTGRES_PORT', '5432'),
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Asia/Kolkata'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'apps.authentication.api_key_auth.APIKeyAuthentication',
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',
    ),
    'DEFAULT_PAGINATION_CLASS': 'apps.common.pagination.StandardPageNumberPagination',
    'PAGE_SIZE': 20,
    'DEFAULT_FILTER_BACKENDS': (
        'django_filters.rest_framework.DjangoFilterBackend',
        'rest_framework.filters.SearchFilter',
        'rest_framework.filters.OrderingFilter',
    ),
    'EXCEPTION_HANDLER': 'apps.common.exceptions.custom_exception_handler',
}

SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=int(os.environ.get('JWT_ACCESS_TOKEN_LIFETIME', 1440))),
    'REFRESH_TOKEN_LIFETIME': timedelta(minutes=int(os.environ.get('JWT_REFRESH_TOKEN_LIFETIME', 10080))),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
    'AUTH_HEADER_TYPES': ('Bearer',),
    'USER_ID_FIELD': 'id',
    'USER_ID_CLAIM': 'user_id',
}

CORS_ALLOWED_ORIGINS = [
    "https://hero.pramaanu.co.in",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]
CORS_ALLOW_CREDENTIALS = True

CSRF_TRUSTED_ORIGINS = [
    "https://hero.pramaanu.co.in",
    "https://*.pramaanu.co.in",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]

CHANNEL_LAYERS = {
    'default': {
        'BACKEND': 'channels.layers.InMemoryChannelLayer'
    }
}

# ILYNC Integration Configuration
ILYNC_BASE_URL = os.environ.get('ILYNC_BASE_URL', 'https://ilync.tech')
ILYNC_API_TOKEN = os.environ.get('ILYNC_API_TOKEN', '')
ILYNC_REFRESH_TOKEN = os.environ.get('ILYNC_REFRESH_TOKEN', '')
ILYNC_PHONE_NUMBER = os.environ.get('ILYNC_PHONE_NUMBER', '')
ILYNC_PASSWORD = os.environ.get('ILYNC_PASSWORD', '')

# HDD Fiber Integration Configuration
HDD_FIBER_BASE_URL = os.environ.get('HDD_FIBER_BASE_URL') or os.environ.get('FIBERFORCE_BASE_URL', 'https://api.hdd.fiberforce.in')
HDD_FIBER_API_KEY = os.environ.get('HDD_FIBER_API_KEY') or os.environ.get('FIBERFORCE_API_KEY', '')

# ILYNC Task Execution Telemetry Timeout (connect, read) in seconds
def _parse_task_execution_timeout():
    val = os.environ.get('ILYNC_TASK_EXECUTION_TIMEOUT')
    if val:
        try:
            if ',' in val:
                c, r = val.split(',', 1)
                return (float(c.strip()), float(r.strip()))
            return float(val.strip())
        except (ValueError, TypeError):
            pass
    connect_to = float(os.environ.get('ILYNC_TASK_EXECUTION_CONNECT_TIMEOUT', 2.0))
    read_to = float(os.environ.get('ILYNC_TASK_EXECUTION_READ_TIMEOUT', 4.0))
    return (connect_to, read_to)

ILYNC_TASK_EXECUTION_TIMEOUT = _parse_task_execution_timeout()
ILYNC_TASK_EXECUTION_MAX_WORKERS = int(os.environ.get('ILYNC_TASK_EXECUTION_MAX_WORKERS', 10))
ILYNC_TASK_EXECUTION_BATCH_TIMEOUT = float(os.environ.get('ILYNC_TASK_EXECUTION_BATCH_TIMEOUT', 60.0))

# NetInfra / iLync Outbound Call Limits & Rate Protection
ILYNC_MAX_CALLS_PER_MINUTE = int(os.environ.get('ILYNC_MAX_CALLS_PER_MINUTE', 600))
ILYNC_MAX_CALLS_PER_HOUR = int(os.environ.get('ILYNC_MAX_CALLS_PER_HOUR', 10000))
ILYNC_MAX_CALLS_PER_DAY = int(os.environ.get('ILYNC_MAX_CALLS_PER_DAY', 100000))
ILYNC_MAX_USER_CALLS_PER_MINUTE = int(os.environ.get('ILYNC_MAX_USER_CALLS_PER_MINUTE', 30))
ILYNC_MAX_VENDOR_CALLS_PER_MINUTE = int(os.environ.get('ILYNC_MAX_VENDOR_CALLS_PER_MINUTE', 30))
ILYNC_MAX_EXECUTION_CALLS_PER_MINUTE = int(os.environ.get('ILYNC_MAX_EXECUTION_CALLS_PER_MINUTE', 0))
ILYNC_MAX_CONCURRENT_REQUESTS = int(os.environ.get('ILYNC_MAX_CONCURRENT_REQUESTS', 12))
ILYNC_429_COOLDOWN_SECONDS = int(os.environ.get('ILYNC_429_COOLDOWN_SECONDS', 60))

# BharatNet Phase-3 T&D Monitoring API Configuration
BHARATNET_API_USERNAME = os.environ.get('BHARATNET_API_USERNAME', 'bharatnet_service')
BHARATNET_API_PASSWORD = os.environ.get('BHARATNET_API_PASSWORD', 'BharatNet@2026!Secure')
BHARATNET_ALLOWED_CIRCLES = os.environ.get('BHARATNET_ALLOWED_CIRCLES', '*')
BHARATNET_CLIENT_KEY = os.environ.get('BHARATNET_CLIENT_KEY', '')
HERO_PUBLIC_URL = os.environ.get('HERO_PUBLIC_URL', 'https://hero.pramaanu.co.in')
PM_BACKEND_INTERNAL_URL = os.environ.get('PM_BACKEND_INTERNAL_URL', 'http://127.0.0.1:8001/api/v1')
HERO_PM_API_KEY = os.environ.get('HERO_PM_API_KEY', '')

# Report Email Scheduler & SMTP Configuration
EMAIL_HOST = os.environ.get('EMAIL_HOST', '')
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', 587) or 587)
EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', 'True') == 'True'
EMAIL_USE_SSL = os.environ.get('EMAIL_USE_SSL', 'False') == 'True'
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL', 'HERO Portal Reports <noreply@hero.pramaanu.co.in>')
EMAIL_BACKEND = os.environ.get(
    'EMAIL_BACKEND',
    'django.core.mail.backends.smtp.EmailBackend'
    if EMAIL_HOST
    else 'django.core.mail.backends.filebased.EmailBackend',
)
EMAIL_FILE_PATH = os.environ.get('EMAIL_FILE_PATH', str(MEDIA_ROOT / 'email_outbox'))
EMAIL_MAX_ATTACHMENT_BYTES = int(os.environ.get('EMAIL_MAX_ATTACHMENT_BYTES', 8 * 1024 * 1024))
REPORT_SCHEDULER_STORAGE_DIR = MEDIA_ROOT / 'report_scheduler_exports'
CELERY_BROKER_URL = os.environ.get('CELERY_BROKER_URL', os.environ.get('REDIS_URL', 'redis://localhost:6379/0'))
CELERY_TIMEZONE = TIME_ZONE



