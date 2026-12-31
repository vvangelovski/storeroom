"""Private part storage. SQL is the commit record."""

import os
from pathlib import Path
from typing import Protocol
from uuid import UUID, uuid4

from django.conf import settings
from django.utils.module_loading import import_string


class Stage(Protocol):
    def put(self, data: bytes) -> str: ...
    def read(self, key: str) -> bytes: ...
    def discard(self, key: str) -> None: ...


def backend(alias):
    factory, config = settings.STOREROOM_STAGES[alias]
    return import_string(factory)(config)


class Directory:
    def __init__(self, root):
        self.root = Path(root)
        if not self.root.is_absolute() or not self.root.is_dir():
            raise ValueError("Provision an absolute private directory")

    def put(self, data):
        key = uuid4().hex
        with os.fdopen(
            os.open(self.root / key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
        ) as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        fd = os.open(self.root, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        return key

    def read(self, key):
        with (self.root / UUID(key).hex).open("rb") as file:
            return file.read(4194305)

    def discard(self, key):
        (self.root / UUID(key).hex).unlink(missing_ok=True)


def orphans(alias):
    """Report uncommitted directory entries. Quiesce writers before interpreting."""
    from itertools import batched
    from re import fullmatch

    from .models import Part

    directory = backend(alias)
    if not isinstance(directory, Directory):
        raise ValueError("Directory only")
    names = (
        path.name
        for path in directory.root.iterdir()
        if fullmatch("[0-9a-f]{32}", path.name)
        and not path.is_symlink()
        and path.is_file()
    )
    for batch in batched(names, 400):
        known = Part.objects.filter(stage=alias, locator__in=batch).values_list(
            "locator", flat=True
        )
        yield from sorted(set(batch).difference(known))
