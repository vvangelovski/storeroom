"""One disposable local trial. Run as a module in a fresh interpreter."""

import json
import sqlite3
import tracemalloc
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

import django
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.db import OperationalError, connection

from ci.performance import check


def allow(*args):
    return True


def trial(root):
    from storeroom import documents as d
    from storeroom import multipart as m

    verify = d._verify
    verification_ns = 0

    def observed(*args, **kwargs):
        nonlocal verification_ns
        start = perf_counter_ns()
        verify(*args, **kwargs)
        verification_ns += perf_counter_ns() - start

    def measure(case, stage, fn, *args, **kwargs):
        nonlocal verification_ns
        verification_ns = 0
        tracemalloc.start()
        try:
            start = perf_counter_ns()
            result = fn(*args, **kwargs)
            elapsed = perf_counter_ns() - start
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        print(
            json.dumps(
                dict(
                    case=case,
                    stage=stage,
                    ns=elapsed,
                    peak=peak,
                    verify_ns=verification_ns,
                )
            )
        )
        return result

    def contention():
        try:
            d.reserve(
                tenant="lab",
                key="busy",
                request="one",
                expected=0,
                size=1,
                digest=sha256(b"x").hexdigest(),
            )
        except OperationalError as error:
            if "database is locked" in str(error):
                return
            raise
        raise RuntimeError("Expected SQLite lock")

    blocker = sqlite3.connect(root / "db", timeout=0.05)
    try:
        blocker.execute("BEGIN IMMEDIATE")
        measure("sqlite", "busy", contention)
    finally:
        blocker.close()
    check(not d.Document.objects.exists())

    for case, size in (
        ("tiny", 64),
        ("large", 2**20),
        ("sql", m.CHUNK + 64),
        ("directory", m.CHUNK + 64),
    ):
        settings.STOREROOM_STAGE = "disk" if case == "directory" else ""
        data = b"a" * (size - 64) + b"b" * 64
        row = measure(
            case,
            "reserve",
            d.reserve,
            tenant="lab",
            key=case,
            request="one",
            expected=0,
            size=size,
            digest=sha256(data).hexdigest(),
        )
        args = ("lab", row.pk)
        if size > m.CHUNK:
            for index, label in ((1, "put1"), (0, "put0"), (0, "duplicate")):
                part = data[index * m.CHUNK : (index + 1) * m.CHUNK]
                new = measure(
                    case,
                    label,
                    m.put,
                    *args,
                    index,
                    part,
                    digest=sha256(part).hexdigest(),
                    authorize=allow,
                )
                check(new is (label != "duplicate"))
            measure(case, "assemble", m.assemble, *args, authorize=allow)
        else:
            measure(case, "write", d.write, *args, ContentFile(data))
        row.refresh_from_db()
        measure(case, "verify", verify, row)
        with patch.object(d, "_verify", observed):
            revision = measure(case, "finalize", d.finalize, *args, authorize=allow)
            for _ in range(5):
                check(
                    measure(case, "retry", d.finalize, *args, authorize=allow).pk
                    == revision.pk
                )
        connection.close()
        check(d.Revision.objects.filter(document__key=case).count() == 1)
        with d.open_revision("lab", case, 1) as stream:
            check(stream.read() == data)


def main():
    if tracemalloc.is_tracing():
        raise RuntimeError("Start with tracing off")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        stage = root / "stage"
        stage.mkdir()
        settings.configure(
            SECRET_KEY="disposable",
            INSTALLED_APPS=["storeroom"],
            DATABASES={
                "default": dict(
                    ENGINE="django.db.backends.sqlite3",
                    NAME=root / "db",
                    OPTIONS={"timeout": 0.05},
                )
            },
            MEDIA_ROOT=str(root / "media"),
            STOREROOM_STAGES={"disk": ("storeroom.stage.Directory", stage)},
        )
        django.setup()
        try:
            call_command("migrate", verbosity=0)
            trial(root)
        finally:
            connection.close()


if __name__ == "__main__":
    main()
