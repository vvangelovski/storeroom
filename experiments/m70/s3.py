"""Synthetic multipart workloads. The default entry point always uses Moto."""

import json
import statistics
from hashlib import sha256
from importlib.metadata import version
from random import Random
from time import perf_counter_ns
from uuid import uuid4

import boto3
import django
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management import call_command


def allow(*args):
    return True


def run(rounds=12):
    from moto import mock_aws

    with mock_aws():
        bucket = "storeroom-compare"
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket=bucket)
        client.put_bucket_versioning(
            Bucket=bucket, VersioningConfiguration={"Status": "Enabled"}
        )
        measure(client, bucket, "us-east-1", rounds=rounds)


def measure(client, bucket, region, *, location="", rounds=12):
    settings.configure(
        SECRET_KEY="disposable",
        INSTALLED_APPS=["storeroom"],
        DATABASES={
            "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}
        },
        STOREROOM_VERSIONED_ALIASES=["default"],
        STORAGES={
            "default": {
                "BACKEND": "storages.backends.s3.S3Storage",
                "OPTIONS": {
                    "bucket_name": bucket,
                    "region_name": region,
                    "location": location,
                },
            }
        },
    )
    django.setup()
    from storeroom import documents as d
    from storeroom import native

    call_command("migrate", verbosity=0)
    rng = Random(70)
    body = rng.randbytes(native.CHUNK * 2)
    digest = sha256(body).hexdigest()
    parts = [body[: native.CHUNK], body[native.CHUNK :]]
    modes = ["boto3", "django-storages", "native"]
    samples = {m: [] for m in modes}
    for iteration in range(rounds):
        rng.shuffle(modes)
        for mode in modes:
            key = uuid4().hex
            params = {"Bucket": bucket, "Key": f"{location}/{key}" if location else key}
            start = perf_counter_ns()
            if mode == "native":
                row = d.reserve(
                    tenant="demo",
                    key=key,
                    request="one",
                    size=len(body),
                    expected=0,
                    digest=digest,
                )
                native.begin("demo", row.pk, authorize=allow)
                for number, data in enumerate(parts, 1):
                    if number == 2:
                        native.begin("demo", row.pk, authorize=allow)
                        if [
                            item[:2]
                            for item in native.status("demo", row.pk, authorize=allow)
                        ] != [(1, len(parts[0]))]:
                            raise RuntimeError("Resume manifest mismatch")
                    native.put("demo", row.pk, number, data, authorize=allow)
                pinned = native.complete("demo", row.pk, authorize=allow)
                params["Key"] = f"{location}/{row.name}" if location else row.name
                written = perf_counter_ns()
                d.finalize("demo", row.pk, authorize=allow)
            else:
                if mode == "boto3":
                    upload = client.create_multipart_upload(**params)["UploadId"]
                    manifest = []
                    for number, data in enumerate(parts, 1):
                        etag = client.upload_part(
                            **params, UploadId=upload, Body=data, PartNumber=number
                        )["ETag"]
                        manifest.append({"PartNumber": number, "ETag": etag})
                    pinned = client.complete_multipart_upload(
                        **params, UploadId=upload, MultipartUpload={"Parts": manifest}
                    )["VersionId"]
                else:
                    actual = default_storage.save(key, ContentFile(body))
                    params["Key"] = f"{location}/{actual}" if location else actual
                    pinned = client.head_object(**params)["VersionId"]
                written = perf_counter_ns()
                with client.get_object(**params, VersionId=pinned)["Body"] as stream:
                    checksum = sha256()
                    while block := stream.read(65536):
                        checksum.update(block)
                if checksum.hexdigest() != digest:
                    raise RuntimeError("Digest mismatch")
            end = perf_counter_ns()
            if location:
                print(
                    json.dumps(dict(cleanup_candidate=params, version=pinned)),
                    flush=True,
                )
            if iteration >= min(2, rounds - 1):
                samples[mode].append([(written - start) / 1e6, (end - start) / 1e6])
    print(
        json.dumps(
            {
                "versions": {
                    v: version(v)
                    for v in (
                        ("django", "boto3", "django-storages")
                        if location
                        else ("django", "moto", "boto3", "django-storages")
                    )
                },
                "bytes": len(body),
            }
        )
    )
    for mode, values in samples.items():
        print(
            json.dumps(
                {
                    "mode": mode,
                    "median_ms": [
                        statistics.median(col) for col in zip(*values, strict=True)
                    ],
                    "samples": values,
                }
            )
        )


if __name__ == "__main__":
    run()
