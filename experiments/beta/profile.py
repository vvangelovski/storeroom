"""Run only on disposable tests.settings PostgreSQL."""

import json
import os
import time
import tracemalloc
from collections import Counter
from hashlib import sha256
from unittest.mock import patch
from uuid import uuid4

import django
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management import call_command
from django.db import connection


def lsn():
    with connection.cursor() as c:
        c.execute("SELECT pg_current_wal_insert_lsn() - '0/0'::pg_lsn")
        return int(c.fetchone()[0])


def main():
    if (
        not os.getenv("STOREROOM_PG")
        or os.getenv("STOREROOM_S3")
        or os.environ["DJANGO_SETTINGS_MODULE"] != "tests.settings"
    ):
        raise RuntimeError
    django.setup()
    from django.conf import settings

    from storeroom import documents as d
    from storeroom import multipart as mp

    call_command("migrate", verbosity=0)
    data = b"x" * (8 << 20)
    block = data[: mp.CHUNK]
    digest = sha256(data).hexdigest()
    part = sha256(block).hexdigest()

    def allow(*args):
        return True

    counts = Counter()
    key = ""

    def trace(execute, sql, params, many, context):
        counts[sql.split()[0]] += 1
        return execute(sql, params, many, context)

    for i in range(7):
        for op in ["write", "read", "sql"] + (
            ["disk"] if os.getenv("PROFILE_DISK") else []
        ):
            settings.STOREROOM_STAGE = "disk" if op == "disk" else ""
            settings.STOREROOM_STAGES = {
                "disk": ("storeroom.stage.Directory", settings.MEDIA_ROOT)
            }
            counts.clear()
            before = lsn()
            with (
                connection.execute_wrapper(trace),
                patch.object(
                    default_storage, "save", wraps=default_storage.save
                ) as save,
                patch.object(
                    default_storage, "open", wraps=default_storage.open
                ) as opened,
                patch.object(
                    default_storage, "exists", wraps=default_storage.exists
                ) as exists,
            ):
                if not i:
                    tracemalloc.start()
                start = time.perf_counter()
                if op == "read":
                    result = d.read_bytes("demo", key, 1)
                else:
                    key = uuid4().hex
                    row = d.reserve(
                        tenant="demo",
                        key=key,
                        expected=0,
                        request="one",
                        digest=digest,
                        size=len(data),
                    )
                    if op == "write":
                        d.write("demo", row.pk, ContentFile(data))
                    else:
                        for n in range(2):
                            mp.put(
                                "demo", row.pk, n, block, digest=part, authorize=allow
                            )
                        mp.assemble("demo", row.pk, authorize=allow)
                    d.finalize("demo", row.pk, authorize=allow)
                ms = (time.perf_counter() - start) * 1000
                peak = None if i else tracemalloc.get_traced_memory()[1]
                tracemalloc.stop()
            if op == "read" and result != data:
                raise RuntimeError
            print(
                json.dumps(
                    dict(
                        op=op,
                        i=i,
                        ms=ms,
                        peak=peak,
                        sql=counts,
                        wal=lsn() - before,
                        save=save.call_count,
                        open=opened.call_count,
                        exists=exists.call_count,
                    )
                ),
                flush=True,
            )


if __name__ == "__main__":
    main()
