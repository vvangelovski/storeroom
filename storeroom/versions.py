"""Optional version pinning for private django-storages S3 aliases."""

from contextlib import closing
from django.conf import settings
from django.core.files.storage import storages


def _client(storage, name):
    from storages.utils import clean_name

    if storage.gzip:
        raise ValueError("Versioned content requires uncompressed S3 storage")
    return storage.connection.meta.client, dict(
        Bucket=storage.bucket_name, Key=storage._normalize_name(clean_name(name))
    )


def latest(alias, name):
    if alias not in getattr(settings, "STOREROOM_VERSIONED_ALIASES", ()):
        return ""
    client, params = _client(storages[alias], name)
    version = client.head_object(**params).get("VersionId")
    if not version or version == "null":
        raise ValueError("Enable S3 bucket versioning before uploading")
    return version


def source(row):
    from .documents import MissingObject

    storage = storages[row.storage]
    if row.version:
        client, params = _client(storage, row.name)
        try:
            result = client.get_object(**params, VersionId=row.version)
        except client.exceptions.ClientError as exc:
            if exc.response["Error"]["Code"] in ("NoSuchKey", "NoSuchVersion", "404"):
                raise MissingObject("Missing version") from exc
            raise
        if result.get("VersionId") != row.version:
            result["Body"].close()
            raise MissingObject("Unexpected storage version")
        return closing(result["Body"])
    if not storage.exists(row.name):
        raise MissingObject("Missing object")
    return storage.open(row.name, "rb")
