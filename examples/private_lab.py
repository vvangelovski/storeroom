"""Single operator, trusted local disposable data only."""

import os


def check_directory(base, *names):
    if (
        base.is_symlink()
        or base.stat().st_uid != os.getuid()
        or base.stat().st_mode & 0o077
    ):
        raise SystemExit("Use a private directory from mktemp -d")
    for name in names:
        root = base / name
        if root.is_symlink() or any(p.is_symlink() for p in root.rglob("*")):
            raise SystemExit("Unexpected link in lab")
