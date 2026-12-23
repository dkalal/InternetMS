"""
Django settings for internetservices project.
"""

import os
import dj_database_url
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
# The local showcase must never inherit office database or SMTP settings.
SHOWCASE_MODE = os.environ.get('DJANGO_SETTINGS_MODULE') == 'internetservices.showcase_settings'
if not SHOWCASE_MODE:
    load_dotenv(BASE_DIR / '.env')
runtime_env = {} if SHOWCASE_MODE else os.environ

def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in runtime_env.get(name, default).split(",") if item.strip()]

DEBUG = runtime_env.get('DJANGO_DEBUG', '1') == '1'

SECRET_KEY = runtime_env.get('DJANGO_SECRET_KEY', 'dev-only-insecure-secret-key')
if not DEBUG and SECRET_KEY == 'dev-only-insecure-secret-key':
    raise RuntimeError('DJANGO_SECRET_KEY is required when DJANGO_DEBUG=0.')

# Separate, rotatable application key ring for Technician bank account numbers.
# Never fall back to Django's SECRET_KEY or a source-controlled development key.
TECHNICIAN_PAYOUT_ACCOUNT_ENCRYPTION_KEYS = env_list(
    'TECHNICIAN_PAYOUT_ACCOUNT_ENCRYPTION_KEYS',
)

ALLOWED_HOSTS = env_list('DJANGO_ALLOWED_HOSTS', 'internet.home.arpa,10.10.10.254,localhost,127.0.0.1')

# Always trust the Railway domain + any extra origins from env
_extra_origins = env_list('DJANGO_CSRF_TRUSTED_ORIGINS')
CSRF_TRUSTED_ORIGINS = ['https://internetms.up.railway.app'] + _extra_origins

USE_X_FORWARDED_HOST = True
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# Railway terminates TLS at the proxy. Keep local development convenient while
# making secure transport and cookies the production default.
SECURE_SSL_REDIRECT = not DEBUG and runtime_env.get('DJANGO_SECURE_SSL_REDIRECT', '1') == '1'
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
# Cookies are scoped by host and path, not by port. Application-specific
# names prevent this service on :8000 from overwriting AssetMS on :8001.
SESSION_COOKIE_NAME = runtime_env.get('DJANGO_SESSION_COOKIE_NAME', 'jsinternet_sessionid')
CSRF_COOKIE_NAME = runtime_env.get('DJANGO_CSRF_COOKIE_NAME', 'jsinternet_csrftoken')
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True
SECURE_HSTS_SECONDS = int(runtime_env.get('DJANGO_SECURE_HSTS_SECONDS', '31536000')) if not DEBUG else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = not DEBUG
SECURE_HSTS_PRELOAD = not DEBUG and runtime_env.get('DJANGO_SECURE_HSTS_PRELOAD', '0') == '1'
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'rest_framework',
    'rest_framework.authtoken',
    'customers',
    'services',
    'products',
    'billing',
    'messaging',
    'audit',
    'integrations',
    'custom_fields',
    'inventory',
    'crispy_forms',
    'crispy_bootstrap5',
    'users',
    'work_reports',
    'django.contrib.humanize',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'users.middleware.ActiveOrganizationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'internetservices.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'internetservices.context_processors.global_settings',
                'users.context_processors.active_organization',
                'work_reports.context_processors.work_report_navigation',
                'inventory.context_processors.inventory_access',
            ],
        },
    },
]

WSGI_APPLICATION = 'internetservices.wsgi.application'

# Database - uses DATABASE_URL in production, falls back to SQLite locally if
# the PostgreSQL driver is unavailable on this machine.
DATABASE_URL = runtime_env.get('DATABASE_URL')

def _postgres_driver_available() -> bool:
    try:
        import psycopg  # noqa: F401
        return True
    except Exception:
        try:
            import psycopg2  # noqa: F401
            return True
        except Exception:
            return False


if DATABASE_URL and (not DEBUG or _postgres_driver_available()):
    DATABASES = {'default': dj_database_url.parse(DATABASE_URL, conn_max_age=600)}
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }

def env_bool(name, default=False):
    value = runtime_env.get(name, str(default)).strip().lower()
    if value not in {'1', '0', 'true', 'false', 'yes', 'no', 'on', 'off'}:
        raise ValueError(f'{name} must be a boolean')
    return value in {'1', 'true', 'yes', 'on'}


# Email transport is independent of debug mode.
EMAIL_BACKEND = runtime_env.get('EMAIL_BACKEND', 'django.core.mail.backends.console.EmailBackend')
EMAIL_HOST = runtime_env.get('EMAIL_HOST', 'smtp.gmail.com')
EMAIL_PORT = int(runtime_env.get('EMAIL_PORT', '587'))
EMAIL_USE_TLS = env_bool('EMAIL_USE_TLS', True)
EMAIL_USE_SSL = env_bool('EMAIL_USE_SSL', False)
if EMAIL_USE_TLS and EMAIL_USE_SSL:
    raise ValueError('EMAIL_USE_TLS and EMAIL_USE_SSL cannot both be enabled')
EMAIL_HOST_USER = runtime_env.get('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = runtime_env.get('EMAIL_HOST_PASSWORD', '')
EMAIL_TIMEOUT = int(runtime_env.get('EMAIL_TIMEOUT', '15'))
APP_BASE_URL = runtime_env.get('APP_BASE_URL', '').rstrip('/')
INVITATION_EXPIRY_HOURS = int(runtime_env.get('INVITATION_EXPIRY_HOURS', '48'))
INVITATION_RESEND_COOLDOWN_SECONDS = int(runtime_env.get('INVITATION_RESEND_COOLDOWN_SECONDS', '60'))

DEFAULT_FROM_EMAIL = runtime_env.get('DEFAULT_FROM_EMAIL', 'JS Business Management System <no-reply@example.com>')
EMAIL_SUBJECT_PREFIX = '[JS Business Management System] '
SERVER_EMAIL = runtime_env.get('SERVER_EMAIL', '')

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Africa/Dar_es_Salaam'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage',
    },
}

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

CRISPY_ALLOWED_TEMPLATE_PACKS = "bootstrap5"
CRISPY_TEMPLATE_PACK = "bootstrap5"

LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'main_app:workspace_home'
LOGOUT_REDIRECT_URL = None

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework.authentication.TokenAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
    'DEFAULT_PAGINATION_CLASS': 'integrations.pagination.IntegrationPagination',
    'PAGE_SIZE': int(runtime_env.get('INTEGRATION_API_PAGE_SIZE', '50')),
    'DEFAULT_THROTTLE_CLASSES': [
        'integrations.services.IntegrationBurstThrottle',
        'integrations.services.IntegrationSustainedThrottle',
    ],
    'DEFAULT_THROTTLE_RATES': {
        'integration_burst': runtime_env.get('INTEGRATION_API_BURST_RATE', '30/min'),
        'integration_sustained': runtime_env.get('INTEGRATION_API_SUSTAINED_RATE', '500/day'),
    },
}

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'filters': {'redact_invitation_tokens': {'()': 'internetservices.log_filters.RedactInvitationTokens'}},
    'formatters': {
        'verbose': {
            'format': '{levelname} {asctime} {module} {process:d} {thread:d} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
            'filters': ['redact_invitation_tokens'],
        },
    },
    'root': {
        'handlers': ['console'],
        'level': 'INFO',
    },
    'loggers': {
        'django': {
            'handlers': ['console'],
            'level': runtime_env.get('DJANGO_LOG_LEVEL', 'INFO'),
            'propagate': False,
        },
    },
}
