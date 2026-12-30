import os
from importlib.util import find_spec
from tempfile import TemporaryDirectory

SECRET_KEY = "disposable"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
INSTALLED_APPS = ["storeroom", "examples.contracts"]
if find_spec("attachments_framework"):
    INSTALLED_APPS += [
        "django.contrib.auth",
        "django.contrib.contenttypes",
        "attachments_framework",
    ]
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
if os.getenv("STOREROOM_PG"):
    DATABASES["default"] = dict(
        ENGINE="django.db.backends.postgresql",
        NAME="postgres",
        HOST="127.0.0.1",
        USER="postgres",
        PASSWORD=os.environ["POSTGRES_PASSWORD"],
        PORT=os.environ["STOREROOM_PG"],
    )
root = TemporaryDirectory()
MEDIA_ROOT = root.name
if os.getenv("STOREROOM_S3"):
    STORAGES = {
        "default": dict(
            BACKEND="storages.backends.s3.S3Storage",
            OPTIONS=dict(
                bucket_name="storeroom-trial",
                endpoint_url="http://127.0.0.1:" + os.environ["STOREROOM_S3"],
                access_key=os.environ["RUSTFS_ACCESS_KEY"],
                secret_key=os.environ["RUSTFS_SECRET_KEY"],
                region_name="us-east-1",
                addressing_style="path",
                signature_version="s3v4",
            ),
        )
    }
STORAGES = globals().get(
    "STORAGES", {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
)
STORAGES["backup"] = {
    "BACKEND": "django.core.files.storage.FileSystemStorage",
    "OPTIONS": {"location": root.name + "/backup"},
}
