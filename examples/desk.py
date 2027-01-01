"""Private Django lab setup for the desk and inspection CLIs."""

import argparse
from pathlib import Path

import django
from django.conf import settings
from django.core.management import call_command

from .private_lab import check_directory


def start(name, actions):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("action", choices=["init", *actions])
    args = parser.parse_args()
    base = args.directory.absolute()
    check_directory(base, name)
    root = base / name
    if args.action == "init":
        root.mkdir(mode=0o700)
    elif root.is_symlink() or not (root / "db").is_file():
        parser.error("Run init in a fresh directory first")
    settings.configure(
        INSTALLED_APPS=["storeroom"],
        SECRET_KEY="fixture",
        MEDIA_ROOT=root / "media",
        DATABASES={
            "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": root / "db"}
        },
    )
    django.setup()
    if args.action == "init":
        call_command("migrate", verbosity=0)
        print(name, "ready")
        raise SystemExit
    return args.action


def require(condition):
    if not condition:
        raise RuntimeError(
            "Unexpected history. Preserve this directory for inspection."
        )
