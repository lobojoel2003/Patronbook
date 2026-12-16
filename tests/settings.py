"""Settings for the test suite: the real settings with fast hashing and in-memory email."""

import os

os.environ.setdefault("PATRONBOOK_SECRET_KEY", "test-secret-key-not-for-production")
os.environ.setdefault("PATRONBOOK_HTTPS", "0")

from patronbook.settings import *  # noqa: F403
from patronbook.settings import MIDDLEWARE, STORAGES

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
STORAGES["staticfiles"]["BACKEND"] = "django.contrib.staticfiles.storage.StaticFilesStorage"
LOGGING = {"version": 1, "disable_existing_loggers": False}
MIDDLEWARE = [m for m in MIDDLEWARE if "whitenoise" not in m]
