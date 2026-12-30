"""Small paired local-domain comparison. No external storage."""

import inspect
import json
import tracemalloc
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from uuid import uuid4

import django
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.db import transaction
from PIL import Image


def main(emulated=False):
    with TemporaryDirectory() as root:
        settings.configure(
            SECRET_KEY="trial",
            MEDIA_ROOT=root,
            MEDIA_URL="/media/",
            STORAGES={
                "default": dict(BACKEND="django.core.files.storage.FileSystemStorage"),
                "backup": dict(
                    BACKEND="django.core.files.storage.FileSystemStorage",
                    OPTIONS={"location": root + "/backup"},
                ),
            },
            DATABASES={
                "default": dict(ENGINE="django.db.backends.sqlite3", NAME=":memory:")
            },
            INSTALLED_APPS=[
                "django.contrib.auth",
                "django.contrib.contenttypes",
                "easy_thumbnails",
                "filer",
                "attachments_framework",
                "storeroom",
                "experiments.beta",
                "django_cleanup.apps.CleanupSelectedConfig",
            ],
        )
        django.setup()
        call_command("migrate", run_syncdb=True, verbosity=0)
        if emulated:
            import boto3
            from boto3.s3.transfer import TransferConfig
            from django.test import override_settings
            from moto import mock_aws

            with mock_aws():
                client = boto3.client("s3", region_name="us-east-1")
                client.create_bucket(Bucket="beta-domain")
                stores = {
                    alias: dict(
                        BACKEND="storages.backends.s3.S3Storage",
                        OPTIONS=dict(
                            bucket_name="beta-domain",
                            region_name="us-east-1",
                            location=alias,
                            transfer_config=TransferConfig(use_threads=False),
                        ),
                    )
                    for alias in ("default", "backup")
                }
                with override_settings(STORAGES=stores):
                    measure(Path(root), client)
        else:
            measure(Path(root))


def measure(root, client=None):
    from attachments_framework.models import Attachment
    from filer.models import File

    from storeroom import api, lifecycle, maintenance
    from storeroom import documents as d
    from storeroom.models import Revision

    from .models import Checked, Clean, Photo, Plain

    def plain(model, key, n, data):
        row = model()
        name = uuid4().hex + suffix
        if model == File:
            row.original_filename = name
        row.file.save(name, ContentFile(data))
        return row

    def attachment(model, key, n, data):
        row = Attachment(name=uuid4().hex + suffix)
        row.file.name = row.generate_file_path()
        row.save()
        row.save_file(ContentFile(data), len(data))
        row.mark_upload_completed()
        return row

    def checked(model, key, n, data):
        with transaction.atomic():
            row = Checked(key=key, revision=n, digest=sha256(data).hexdigest())
            for field in [row.file, row.backup]:
                field.save(uuid4().hex + suffix, ContentFile(data), save=False)
                with field.open("rb") as f:
                    if sha256(f.read()).hexdigest() != row.digest:
                        raise RuntimeError
            row.save()
            return row

    def store(model, key, n, data):
        rev = api.publish(
            "demo",
            key,
            ContentFile(data),
            expected=n - 1,
            request=str(n),
            authorize=lambda *_: True,
        )
        lifecycle.replicate("demo", rev.upload_id, "backup")
        return rev

    def read(row, key):
        if isinstance(row, Revision):
            return d.read_bytes("demo", key, 1)
        obj = type(row).objects.get(pk=row.pk)
        with obj.file.open("rb") as f:
            data = f.read()
        if isinstance(obj, Checked) and sha256(data).hexdigest() != obj.digest:
            raise d.Unverified
        return data

    def trial(model, writer, pair, i):
        key = uuid4().hex
        before = usage()
        if i == 0:
            tracemalloc.start()
        start = perf_counter_ns()
        row = writer(model, key, 1, pair[0])
        writer(model, key, 2, pair[1])
        mid = perf_counter_ns()
        actual = read(row, key)
        end = perf_counter_ns()
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        if actual != pair[0]:
            raise RuntimeError("Historical mismatch")
        growth = usage() - before
        name = row.upload.name if model == Revision else row.file.name
        if client:
            client.put_object(
                Bucket="beta-domain", Key="default/" + name, Body=b"damage"
            )
        else:
            path = root / name if model == Revision else Path(row.file.path)
            if not path.resolve().is_relative_to(root.resolve()):
                raise RuntimeError
            path.write_bytes(b"damage")
        detected = False
        recovered = False
        try:
            read(row, key)
        except d.Unverified:
            detected = True
            if model == Revision:
                maintenance.repair(
                    "demo", row.upload_id, row.upload.replica_set.get().pk, apply=True
                )
            elif model == Checked:
                with row.backup.open("rb") as f:
                    body = f.read()
                if sha256(body).hexdigest() != row.digest:
                    raise RuntimeError from None
                row.file.save(uuid4().hex, ContentFile(body))
            recovered = read(row, key) == pair[0]
        print(
            json.dumps(
                dict(
                    mode=model.__name__,
                    suffix=suffix,
                    i=i,
                    write_ms=(mid - start) / 1e6,
                    read_ms=(end - mid) / 1e6,
                    peak=peak if not i else None,
                    growth=growth,
                    detected=detected,
                    recovered=recovered,
                    writer_lines=len(inspect.getsource(writer).splitlines()),
                )
            )
        )

    def usage():
        if client:
            return sum(
                obj["Size"]
                for obj in client.list_objects_v2(Bucket="beta-domain").get(
                    "Contents", []
                )
            )
        return sum(p.stat().st_size for p in root.rglob("*") if p.is_file())

    print(
        json.dumps(
            {
                p: version(p)
                for p in [
                    "django",
                    "django-attachments-framework",
                    "django-cleanup",
                    "django-versatileimagefield",
                    "django-filer",
                    "pillow",
                ]
            }
        )
    )
    rng = Random(93)
    for suffix in [".png", ".txt"]:
        methods = [
            (Plain, plain),
            (Clean, plain),
            (Checked, checked),
            (Attachment, attachment),
            (Revision, store),
            (File, plain),
        ]
        if suffix == ".png":
            methods.append((Photo, plain))
        if client:
            methods = [(Plain, plain), (Checked, checked), (Revision, store)]
        for i in range(7):
            pair = []
            for n in range(2):
                if suffix == ".png":
                    stream = BytesIO()
                    Image.frombytes(
                        "RGB", (192, 192), rng.randbytes(192 * 192 * 3)
                    ).save(stream, "PNG")
                    pair.append(stream.getvalue())
                else:
                    pair.append(f"Quote {n}\n".encode() * 1024)
            rng.shuffle(methods)
            for model, writer in methods:
                trial(model, writer, pair, i)


if __name__ == "__main__":
    main()
