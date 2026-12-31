from tests.settings import (
    DATABASES,
    DEFAULT_AUTO_FIELD,
    MEDIA_ROOT,
    SECRET_KEY,
    STORAGES,
)

__all__ = ["DATABASES", "DEFAULT_AUTO_FIELD", "MEDIA_ROOT", "SECRET_KEY", "STORAGES"]
INSTALLED_APPS = ["storeroom", "django.contrib.staticfiles"]
STATIC_URL = "/assets/"
STORAGES = {
    **STORAGES,
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
