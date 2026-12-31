"""Run an isolated provider probe. Only local MinIO may create a bucket."""

import json
import os
from tempfile import TemporaryDirectory
from uuid import uuid4

import django
from django.conf import settings
from django.core.files.storage import storages
from django.core.management import call_command


def required(key):
    if not (value := os.getenv(key)):
        raise ValueError(f"Missing {key}")
    return value


def run():
    kind = required("PROVIDER")
    bucket = required("TRIAL_BUCKET")
    location = "storeroom-trial/" + uuid4().hex
    print(f"Trial prefix {location}", flush=True)
    options = {"location": location}
    factory = {
        "minio": "Compatible",
        "aws": "S3",
        "r2": None,
        "azure": "Azure",
        "gcs": "GCS",
    }[kind]
    caps = {"latest", "read"} if factory else set()
    if kind == "azure":
        backend = "storages.backends.azure_storage.AzureStorage"
        options.update(
            azure_container=bucket,
            account_name=required("AZURE_ACCOUNT"),
            sas_token=required("AZURE_SAS"),
        )
    elif kind == "gcs":
        from google.oauth2.service_account import Credentials

        backend = "storages.backends.gcloud.GoogleCloudStorage"
        options.update(
            bucket_name=bucket,
            credentials=Credentials.from_service_account_info(
                json.loads(required("GCS_JSON"))
            ),
            gzip=False,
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
            options.update(
                region_name=required("TRIAL_REGION"),
                security_token=os.getenv("TRIAL_TOKEN") or None,
            )
            caps.update({"presign", "range_read", "protect", "retention"})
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
                "backup": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
            },
            STOREROOM_PROVIDERS={"default": "storeroom.versions." + factory}
            if factory
            else {},
        )
        django.setup()
        from experiments.beta.qualify import qualify

        store = storages["default"]
        if kind == "minio":
            client = store.connection.meta.client
            client.create_bucket(Bucket=bucket)
            client.put_bucket_versioning(
                Bucket=bucket, VersioningConfiguration={"Status": "Enabled"}
            )
        if kind == "aws":
            from experiments.m70.aws import check

            check(store.connection.meta.client, bucket, required("TRIAL_OWNER"))
        if store.exists("probe"):
            raise RuntimeError("Unexpected prefix collision")
        call_command("migrate", verbosity=0)
        write = os.getenv("WRITE") == "true"
        result = qualify("default", "backup", expected=caps, write=write)
        print(
            json.dumps(
                {"provider": kind, "prefix": location, "write": write, "report": result}
            )
        )


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        if os.getenv("PROVIDER") == "minio":
            raise
        raise SystemExit(
            f"Provider check failed ({type(exc).__name__}). Inspect sandbox and trial prefix."
        ) from None
