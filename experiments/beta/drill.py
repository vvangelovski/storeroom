"""Offline cold backup of a disposable SQLite database and private media."""

import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

import django
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.db import connection


def configure(root):
    settings.configure(
        SECRET_KEY="trial",
        INSTALLED_APPS=["storeroom"],
        DATABASES={
            "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": root / "db"}
        },
        MEDIA_ROOT=str(root / "objects"),
    )
    django.setup()
    call_command("migrate", verbosity=0)


def main():
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "live"
        root.mkdir()
        configure(root)
        from storeroom import api, documents, lifecycle
        from storeroom.models import Hold

        rev = api.publish(
            "a",
            "key",
            ContentFile(b"proof"),
            request="r",
            expected=0,
            authorize=lambda *_: True,
        )
        lifecycle.hold("a", rev.upload_id, "case", "me")
        connection.close()
        backup = shutil.copytree(root, Path(tmp) / "backup")
        root.rename(Path(tmp) / "lost")
        shutil.copytree(backup, root)
        if (
            documents.read_bytes("a", "key", 1) != b"proof"
            or Hold.objects.get().released
        ):
            raise RuntimeError
        print("Recovered exact revision and active hold")
        connection.close()


if __name__ == "__main__":
    main()
