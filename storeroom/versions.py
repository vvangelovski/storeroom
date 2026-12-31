"""Optional capabilities for fixed object versions. Ordinary Django storage needs none."""

from contextlib import closing
from typing import Protocol

from django.conf import settings
from django.core.files.storage import storages
from django.utils.module_loading import import_string


class VersionProvider(Protocol):
    def latest(self, name): ...
    def read(self, name, version, span=None): ...


class Unsupported(Exception):
    pass


def provider(alias, *, required=False):
    factory = getattr(settings, "STOREROOM_PROVIDERS", {}).get(alias)
    if isinstance(factory, str):
        factory = import_string(factory)
    if factory is None and (
        required or alias in getattr(settings, "STOREROOM_VERSIONED_ALIASES", ())
    ):
        factory = S3
    return factory(storages[alias]) if factory else None


def capabilities(alias):
    backend = provider(alias)
    return frozenset(
        name
        for name in ("latest", "read", "presign", "range_read", "retention", "protect")
        if callable(getattr(backend, name, None))
    )


def feature(alias, name):
    backend = provider(alias)
    method = getattr(backend, name, None)
    if not callable(method):
        raise Unsupported(f"{alias} lacks {name}")
    return method


def latest(alias, name):
    backend = provider(alias)
    if backend is None:
        return ""
    version = backend.latest(name)
    if not isinstance(version, str) or not version or version == "null":
        raise ValueError("Enable storage versioning before uploading")
    return version


def source(row):
    from .documents import MissingObject

    if row.version:
        return provider(row.storage, required=True).read(row.name, row.version)
    storage = storages[row.storage]
    if not storage.exists(row.name):
        raise MissingObject("Missing object")
    return storage.open(row.name, "rb")


class S3:
    """Only this class knows django-storages S3 internals."""

    def __init__(self, storage):
        if storage.gzip:
            raise ValueError("Versioned content requires uncompressed S3 storage")
        self.storage = storage
        self.client = storage.connection.meta.client

    def params(self, name):
        from storages.utils import clean_name

        return dict(
            Bucket=self.storage.bucket_name,
            Key=self.storage._normalize_name(clean_name(name)),
        )

    def latest(self, name):
        return self.client.head_object(**self.params(name)).get("VersionId")

    def presign(self, name, size, seconds):
        if (
            self.client.get_bucket_versioning(Bucket=self.storage.bucket_name).get(
                "Status"
            )
            != "Enabled"
        ):
            raise Unsupported("Direct upload requires bucket versioning")
        return self.client.generate_presigned_url(
            "put_object",
            Params=dict(**self.params(name), ContentLength=size),
            ExpiresIn=seconds,
        )

    def range_read(self, name, version, start, end):
        return self.read(name, version, (start, end))

    def read(self, name, version, span=None):
        from .documents import MissingObject, Unverified, VersionMismatch

        params = self.params(name)
        if span:
            params["Range"] = f"bytes={span[0]}-{span[1]}"
        try:
            result = self.client.get_object(**params, VersionId=version)
        except self.client.exceptions.ClientError as exc:
            if exc.response["Error"]["Code"] in ("NoSuchKey", "NoSuchVersion", "404"):
                raise MissingObject("Missing version") from exc
            raise
        if result.get("VersionId") != version:
            result["Body"].close()
            raise VersionMismatch("Unexpected version")
        if span and (
            not result.get("ContentRange", "").startswith(f"bytes {span[0]}-{span[1]}/")
            or result["ContentLength"] != span[1] - span[0] + 1
        ):
            result["Body"].close()
            raise Unverified("Unexpected version or range")
        return closing(result["Body"])

    def retention(self, name, version):
        try:
            result = self.client.get_object_retention(
                **self.params(name), VersionId=version
            )
        except self.client.exceptions.ClientError as exc:
            if exc.response["Error"]["Code"] in (
                "NoSuchObjectLockConfiguration",
                "NoSuchObjectLockConfigurationError",
                "ObjectLockConfigurationNotFoundError",
            ):
                return None
            raise
        rule = result.get("Retention", {})
        if rule and rule.get("Mode") != "COMPLIANCE":
            raise Unsupported("Expected compliance retention")
        return rule.get("RetainUntilDate")

    def protect(self, name, version, until):
        self.client.put_object_retention(
            **self.params(name),
            VersionId=version,
            Retention=dict(Mode="COMPLIANCE", RetainUntilDate=until),
        )


class Compatible:
    """Versioned S3 subset. No provider retention or presigned writes."""

    def __init__(self, storage):
        self.backend = S3(storage)

    def latest(self, name):
        return self.backend.latest(name)

    def read(self, name, version, span=None):
        return self.backend.read(name, version, span)


class Azure:
    def __init__(self, storage):
        self.storage = storage

    def blob(self, name, version=None):
        return self.storage.client.get_blob_client(
            self.storage._get_valid_path(name), version_id=version
        )

    def latest(self, name):
        return self.blob(name).get_blob_properties().version_id

    def read(self, name, version, span=None):
        from contextlib import nullcontext

        from azure.core.exceptions import ResourceNotFoundError

        from .documents import MissingObject, VersionMismatch

        try:
            stream = self.blob(name, version).download_blob(max_concurrency=1)
        except ResourceNotFoundError as e:
            raise MissingObject(name) from e

        properties = getattr(stream, "properties", None)
        if properties is not None:
            reported = (
                properties.get("version_id")
                if isinstance(properties, dict)
                else getattr(properties, "version_id", None)
            )
            if reported != version:
                close = getattr(stream, "close", None)
                if callable(close):
                    close()
                raise VersionMismatch("Unexpected blob version")
        return nullcontext(stream)


class GCS:
    def __init__(self, storage):
        if storage.gzip:
            raise Unsupported("Disable gzip")
        self.storage = storage

    def latest(self, name):
        blob = self.storage.bucket.get_blob(self.storage._normalize_name(name))
        return str(blob.generation) if blob and blob.generation else ""

    def read(self, name, version, span=None):
        from .documents import MissingObject, VersionMismatch

        blob = self.storage.bucket.get_blob(
            self.storage._normalize_name(name), generation=int(version)
        )
        if blob is None:
            raise MissingObject(name)
        if str(blob.generation) != version:
            raise VersionMismatch("Unexpected generation")
        return blob.open("rb", chunk_size=1024 * 1024, raw_download=True)


def validate(alias):
    """Fail closed on incomplete optional interfaces."""
    offered = capabilities(alias)
    if provider(alias) is not None and not {"latest", "read"} <= offered:
        raise Unsupported("Incomplete version provider")
    if ("protect" in offered) != ("retention" in offered):
        raise Unsupported("Incomplete retention support")
    return offered
