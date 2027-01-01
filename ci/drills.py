"""One serial, bounded rehearsal. No storage aliases from application settings."""

import argparse
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic


def mounted(path):
    if (
        not path.is_absolute()
        or path.resolve(strict=True) != path
        or path.parent == Path("/")
        or not path.parent.is_mount()
        or not path.is_dir()
        or path.stat().st_uid != os.getuid()
        or path.stat().st_mode & 0o077
        or any(path.iterdir())
    ):
        raise ValueError(
            "Require private empty directory directly under a dedicated mount"
        )
    return path


def endurance(root, count):
    import django
    from django.conf import settings
    from django.core.management import call_command

    settings.configure(
        SECRET_KEY="trial",
        INSTALLED_APPS=["storeroom"],
        DATABASES={
            "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": root / "db"}
        },
        STORAGES={
            a: {
                "BACKEND": "django.core.files.storage.FileSystemStorage",
                "OPTIONS": {"location": str(root / a)},
            }
            for a in ("default", "backup")
        },
    )
    django.setup()
    from django.db import connection

    from experiments.beta.qualify import qualify
    from storeroom import documents
    from storeroom.models import Move, Revision

    call_command("migrate", verbosity=0)
    start = monotonic()
    for i in range(count):
        result = qualify("default", "backup", expected=set(), write=True)
        if (
            Move.objects.filter(state="reverted").count() != i + 1
            or Revision.objects.count() != i + 1
        ):
            raise RuntimeError("Checkpoint drift")
        connection.close()
        if documents.read_bytes(result["tenant"], "probe", 1) != b"qualification":
            raise RuntimeError("Reopen failed")
    connection.close()
    print(
        f"{count} migrations, reversals and reopens passed in {monotonic() - start:.2f}s"
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["smoke", "endurance", "mounted"])
    parser.add_argument("--cycles", type=int, default=2)
    parser.add_argument("--directory", type=Path)
    args = parser.parse_args()
    if not 1 <= args.cycles <= 10000 or (args.mode == "smoke" and args.cycles > 2):
        parser.error("Cycle limit exceeded")
    if args.mode != "smoke" and os.getenv("APPROVE_DRILL") != args.mode:
        parser.error("Explicit drill approval required")
    if (args.mode == "mounted") != bool(args.directory):
        parser.error("Use --directory only for mounted")
    parent = mounted(args.directory) if args.directory else None
    with TemporaryDirectory(dir=parent) as tmp:
        root = Path(tmp)
        if parent:
            # Refuse tempfile fallback before running any destructive fixture.
            if root.parent != parent or root.stat().st_dev != parent.stat().st_dev:
                raise RuntimeError("Unexpected device")
        endurance(root, args.cycles)
        subprocess.run(
            [sys.executable, "-m", "tests.local_restart"],
            env=dict(os.environ, TMPDIR=tmp),
            check=True,
            timeout=90,
        )


if __name__ == "__main__":
    main()
