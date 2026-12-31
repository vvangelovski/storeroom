"""Private offline Django test settings. Storage aliases installed by each test."""

SECRET_KEY = "synthetic"
INSTALLED_APPS = ["storeroom"]
USE_TZ = True
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
STORAGES = {}
STOREROOM_OUTBOX = True
