"""Run an isolated provider probe. Only local MinIO may create a bucket."""

import json
import os
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from uuid import uuid4

import django
from django.conf import settings
from django.core.files.storage import storages
from django.core.management import call_command

from ci import sandbox


def interrupt(client, tenant):
    """Drop the body after one byte, without touching the service."""
    from storeroom import documents

    original = client.get_object

    def broken(**kwargs):
        response = original(**kwargs)
        body = response["Body"]
        first = body.read(1)
        body.read = Mock(side_effect=[first, ConnectionResetError()])
        return response

    with patch.object(client, "get_object", broken):
        try:
            documents.read_bytes(tenant, "probe", 1)
        except ConnectionResetError:
            pass
        else:
            raise RuntimeError("Interrupted read accepted")
    if documents.read_bytes(tenant, "probe", 1) != b"qualification":
        raise RuntimeError("Retry mismatch")


def remote(env):
    from boto3.s3.transfer import TransferConfig
    from botocore.config import Config

    if env["PROVIDER"] != "hetzner":
        raise ValueError("Dedicated job required")
    endpoint = sandbox.target(env)
    if not env.get("TRIAL_ACCESS_KEY") or not env.get("TRIAL_SECRET_KEY"):
        raise ValueError("Explicit trial identity required")
    return dict(
        bucket_name=env["TRIAL_BUCKET"],
        endpoint_url=endpoint,
        region_name=env["TRIAL_REGION"],
        access_key=env["TRIAL_ACCESS_KEY"],
        secret_key=env["TRIAL_SECRET_KEY"],
        security_token=env.get("TRIAL_TOKEN") or None,
        transfer_config=TransferConfig(use_threads=False),
        client_config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            connect_timeout=5,
            read_timeout=10,
            retries={"total_max_attempts": 2},
        ),
    )


def required(key):
    if not (value := os.getenv(key)):
        raise ValueError(f"Missing {key}")
    return value


def run():
    kind = required("PROVIDER")
    bucket = required("TRIAL_BUCKET")
    write = sandbox.gate(os.environ) if kind != "minio" else required("WRITE") == "true"
    if kind == "minio" and not write:
        raise ValueError("Disposable MinIO requires write opt-in")
    backup = {"BACKEND": "django.core.files.storage.FileSystemStorage"}
    if kind in {"aws", "gcs"} or any(k.startswith("PEER_") for k in os.environ):
        raise ValueError("Use a single protected provider job")
    location = "storeroom-trial/" + uuid4().hex
    print(f"Trial prefix {location}", flush=True)
    options = {"location": location}
    factory = {
        "minio": "Compatible",
        "hetzner": "Compatible",
        "r2": None,
        "azure": "Azure",
    }[kind]
    caps = {"latest", "read"} if factory else set()
    if kind == "azure":
        backend = "storages.backends.azure_storage.AzureStorage"
        options.update(
            azure_container=bucket,
            account_name=required("AZURE_ACCOUNT"),
            sas_token=required("AZURE_SAS"),
        )
    else:
        backend = "storages.backends.s3.S3Storage"
        options.update(
            bucket_name=bucket,
            access_key=required("TRIAL_ACCESS_KEY"),
            secret_key=required("TRIAL_SECRET_KEY"),
            signature_version="s3v4",
        )
        if kind == "minio":
            options.update(
                region_name="us-east-1",
                endpoint_url="http://127.0.0.1:9000",
                addressing_style="path",
            )
        elif kind == "r2":
            account = required("R2_ACCOUNT")
            if not account.isalnum():
                raise ValueError("Invalid account")
            options.update(
                region_name="auto",
                endpoint_url=f"https://{account}.r2.cloudflarestorage.com",
            )
        else:
            options.update(remote(os.environ))
    with TemporaryDirectory() as root:
        settings.configure(
            SECRET_KEY="trial",
            INSTALLED_APPS=["storeroom"],
            DATABASES={
                "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}
            },
            MEDIA_ROOT=root,
            STORAGES={
                "default": {"BACKEND": backend, "OPTIONS": options},
                "backup": backup,
            },
            STOREROOM_PROVIDERS={
                "default": "storeroom.versions." + factory,
            }
            if factory
            else {},
        )
        django.setup()
        from experiments.beta.qualify import qualify

        store = storages["default"]
        if kind == "minio":
            client = store.connection.meta.client
            if client.meta.endpoint_url != "http://127.0.0.1:9000":
                raise ValueError("Loopback required")
            client.create_bucket(Bucket=bucket)
            client.put_bucket_versioning(
                Bucket=bucket, VersioningConfiguration={"Status": "Enabled"}
            )
        if kind == "hetzner":
            client = store.connection.meta.client
            sandbox.preflight(client, os.environ, location)
        if store.exists("probe"):
            raise RuntimeError("Unexpected prefix collision")
        call_command("migrate", verbosity=0)
        result = qualify("default", "backup", expected=caps, write=write)
        status = "inspect"
        if write:
            status = "manual-cleanup"
            if kind in {"hetzner", "minio"}:
                interrupt(client, result["tenant"])
                sandbox.cleanup(client, bucket, location, result["primary"])
                status = "verified-clean"
        print(
            json.dumps(
                dict(
                    provider=kind,
                    prefix=location,
                    status=status,
                    features=result["features"],
                    destination="disk",
                    interrupted_read=write and kind in {"hetzner", "minio"},
                )
            )
        )


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        raise SystemExit(
            f"Provider check failed ({type(exc).__name__}). Inspect sandbox and trial prefix."
        ) from None
