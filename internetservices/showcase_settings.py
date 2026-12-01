"""Local-only evaluation environment, isolated from the normal application data."""

from secrets import token_urlsafe

from .settings import *  # noqa: F403


SHOWCASE_DIR = BASE_DIR / '.showcase'  # noqa: F405
database_path = SHOWCASE_DIR / 'showcase.sqlite3'
MEDIA_ROOT = SHOWCASE_DIR / 'media'
STATIC_ROOT = SHOWCASE_DIR / 'staticfiles'
for path in (SHOWCASE_DIR, database_path, MEDIA_ROOT, STATIC_ROOT):
    if path.resolve() != path:
        raise RuntimeError('Showcase data paths must stay inside this checkout.')
SHOWCASE_DIR.mkdir(mode=0o700, exist_ok=True)

DEBUG = False
SECRET_KEY = token_urlsafe(48)
ALLOWED_HOSTS = ['localhost', '127.0.0.1', '[::1]']
CSRF_TRUSTED_ORIGINS = []
USE_X_FORWARDED_HOST = False
SECURE_PROXY_SSL_HEADER = None
SESSION_COOKIE_NAME = 'internetms_showcase_session'
CSRF_COOKIE_NAME = 'internetms_showcase_csrf'
EMAIL_BACKEND = 'django.core.mail.backends.dummy.EmailBackend'
DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': database_path}}
MIDDLEWARE = ['internetservices.showcase.LocalShowcaseMiddleware', *MIDDLEWARE]  # noqa: F405
WHITENOISE_AUTOREFRESH = True
WHITENOISE_USE_FINDERS = True
STORAGES = {**STORAGES, 'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}}  # noqa: F405
