"""Run as python -m experiments.m40.bench from a checkout."""

import json
import platform
from hashlib import sha256
from importlib.metadata import version
from math import ceil
from random import Random
from statistics import median
from time import perf_counter_ns
from uuid import uuid4

import django
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.db import connection, models


def run(*, extended=False):
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as root:
        settings.configure(
            SECRET_KEY="trial",
            MEDIA_ROOT=root,
            INSTALLED_APPS=[
                "django.contrib.auth",
                "django.contrib.contenttypes",
                "attachments_framework",
                "storeroom",
            ],
            DATABASES={
                "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}
            },
        )
        django.setup()
        call_command("migrate", verbosity=0)
        measure(extended=extended)


def measure(*, extended=False):
    from attachments_framework.models import Attachment

    from storeroom import documents as d
    from storeroom import multipart as mp
    from storeroom.models import Part

    class Plain(models.Model):
        file = models.FileField()

        class Meta:
            app_label = "benchmark"

    with connection.schema_editor() as editor:
        editor.create_model(Plain)

    def allow(*args):
        return True

    def trial(mode, data, digest):
        key = uuid4().hex
        start = perf_counter_ns()
        if mode in ("field", "checked"):
            row = Plain()
            row.file.save(key, ContentFile(data))
            if mode == "checked":
                with row.file.open("rb") as f:
                    if sha256(f.read()).hexdigest() != digest:
                        raise RuntimeError("Write mismatch")
        elif mode == "attachment":
            row = Attachment(name=key)
            row.file.name = row.generate_file_path()
            row.save()
            row.save_file(ContentFile(data), len(data))
            row.mark_upload_completed()
        else:
            row = d.reserve(
                tenant="test",
                key=key,
                request=key,
                expected=0,
                size=len(data),
                digest=digest,
            )
            if mode == "parts":
                for i, pos in enumerate(range(0, len(data), mp.CHUNK)):
                    chunk = data[pos : pos + mp.CHUNK]
                    mp.put(
                        "test",
                        row.pk,
                        i,
                        chunk,
                        digest=sha256(chunk).hexdigest(),
                        authorize=allow,
                    )
                mp.assemble("test", row.pk, authorize=allow)
            else:
                d.write("test", row.pk, ContentFile(data))
            d.finalize("test", row.pk, authorize=allow)
        middle = perf_counter_ns()
        if mode == "memory":
            actual = d.read_bytes("test", key, 1)
        elif mode in ("field", "checked", "attachment"):
            source = type(row).objects.get(pk=row.pk).file.open("rb")
        else:
            source = d.open_revision("test", key, 1)
        if mode != "memory":
            with source:
                actual = source.read()
        if mode == "checked" and sha256(actual).hexdigest() != digest:
            raise RuntimeError("Read mismatch")
        end = perf_counter_ns()
        if actual != data:
            raise RuntimeError("Wrong content")
        if mode == "parts":
            Part.objects.filter(upload=row).delete()
        return [(middle - start) / 1e6, (end - middle) / 1e6]

    rng = Random(45)
    modes = ["field", "checked", "attachment", "single", "parts"]
    if extended:
        modes.append("memory")
    print(
        json.dumps(
            {
                "python": platform.python_version(),
                "django": django.get_version(),
                "framework": version("django-attachments-framework"),
                "platform": platform.platform(),
            }
        )
    )
    for size in (65536, 8388608):
        data = rng.randbytes(size)
        digest = sha256(data).hexdigest()
        samples = {m: [] for m in modes}
        for iteration in range(32):
            rng.shuffle(modes)
            for mode in modes:
                pair = trial(mode, data, digest)
                if iteration >= 2:
                    samples[mode].append(pair)
        for mode, values in samples.items():
            summary = []
            for series in zip(*values, strict=True):
                summary.extend(
                    [
                        round(median(series), 3),
                        round(sorted(series)[ceil(0.95 * len(series)) - 1], 3),
                    ]
                )
            print(
                json.dumps(
                    {"bytes": size, "mode": mode, "ms": summary, "samples": values}
                ),
                flush=True,
            )


if __name__ == "__main__":
    run()
