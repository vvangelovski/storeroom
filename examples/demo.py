"""Private, ephemeral example settings."""

from pathlib import Path
from tempfile import TemporaryDirectory

SECRET_KEY = "trial"
INSTALLED_APPS = ["storeroom", "examples.maintenance", "examples.procurement"]
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
root = TemporaryDirectory()
STORAGES = {
    name: dict(
        BACKEND="django.core.files.storage.FileSystemStorage",
        OPTIONS={"location": str(Path(root.name) / name)},
    )
    for name in ("default", "backup")
}
