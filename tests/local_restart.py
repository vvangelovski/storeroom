"""Serial, disposable SQLite and filesystem drill. Run as python -m tests.local_restart."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import django
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management import call_command
from django.db import transaction


def phase(root, action):
    settings.configure(
        SECRET_KEY="disposable",
        INSTALLED_APPS=["storeroom"],
        MEDIA_ROOT=root / "media",
        DATABASES={
            "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": root / "db"}
        },
        STOREROOM_OUTBOX=True,
    )
    django.setup()
    from storeroom import documents
    from storeroom.models import Event, Revision
    from tests.test_documents import publish, reserve

    if action == "save":
        call_command("migrate", verbosity=0)
        first = reserve()
        rival = reserve("rival")
        documents.write("shop", rival.pk, ContentFile(b"signed"))
        save = default_storage.save

        def interrupted(*args):
            assert save(*args) == first.name
            os._exit(73)

        with patch.object(default_storage, "save", interrupted):
            documents.write("shop", first.pk, ContentFile(b"signed"))
    elif action == "rollback":
        first = reserve()
        assert first.state == "writing"
        with transaction.atomic():
            assert publish(first).number == 1
            assert Event.objects.count() == 1
            os._exit(74)
    elif action == "commit":
        assert not Revision.objects.exists() and not Event.objects.exists()
        assert publish(reserve()).number == 1
        os._exit(75)
    else:
        first = reserve()
        assert publish(first).number == 1
        try:
            publish(reserve("rival"))
        except documents.Conflict:
            pass
        else:
            raise AssertionError("Stale rival published")
        assert Revision.objects.count() == Event.objects.count() == 1
        with documents.open_revision("shop", "agreement", 1) as stream:
            assert stream.read() == b"signed"
        Path(default_storage.path(first.name)).write_bytes(b"forged")
        try:
            documents.open_revision("shop", "agreement", 1)
        except documents.Unverified:
            print("Restart, rollback, replay, stale writer and integrity checks passed")
        else:
            raise AssertionError("Corruption accepted")


if __name__ == "__main__":
    if sys.flags.optimize:
        raise SystemExit("Assertions required")
    if len(sys.argv) == 1:
        with TemporaryDirectory(dir=os.getenv("TMPDIR")) as root:
            for action, expected in (
                ("save", 73),
                ("rollback", 74),
                ("commit", 75),
                ("verify", 0),
            ):
                result = subprocess.run(
                    [sys.executable, "-m", "tests.local_restart", root, action],
                    timeout=20,
                )
                if result.returncode != expected:
                    raise SystemExit(
                        f"{action} exited {result.returncode}, expected {expected}"
                    )
    else:
        phase(Path(sys.argv[1]), sys.argv[2])
