"""Measure query count, backend calls and traced Python peak on a fresh store."""

import json
import tracemalloc
from hashlib import sha256
from unittest.mock import patch

import django
from django.core.files.base import ContentFile
from django.core.files.storage import storages
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext


def run():
    import os

    if any(os.getenv(key) for key in ("STOREROOM_S3", "STOREROOM_PG")):
        raise RuntimeError("Local only")
    os.environ["DJANGO_SETTINGS_MODULE"] = "tests.settings"
    django.setup()
    from storeroom import documents as d

    call_command("migrate", verbosity=0)
    backend = storages["default"]
    for size in (65536, 8388608):
        data = b"x" * size
        key = str(size)

        def write(data=data, key=key):
            row = d.reserve(
                tenant="demo",
                key=key,
                request="one",
                expected=0,
                digest=sha256(data).hexdigest(),
                size=len(data),
            )
            d.write("demo", row.pk, ContentFile(data))
            d.finalize("demo", row.pk, authorize=lambda *_: True)

        def read(key=key):
            with d.open_revision("demo", key, 1) as source:
                while source.read(65536):
                    pass

        for fn in (write, read):
            with (
                patch.object(backend, "open", wraps=backend.open) as opened,
                patch.object(backend, "save", wraps=backend.save) as saved,
                patch.object(backend, "exists", wraps=backend.exists) as exists,
                CaptureQueriesContext(connection) as queries,
            ):
                tracemalloc.start()
                fn()
                peak = tracemalloc.get_traced_memory()[1]
                tracemalloc.stop()
            print(
                json.dumps(
                    dict(
                        bytes=size,
                        operation=fn.__name__,
                        queries=len(queries),
                        peak=peak,
                        opens=opened.call_count,
                        saves=saved.call_count,
                        exists=exists.call_count,
                    )
                )
            )


if __name__ == "__main__":
    run()
