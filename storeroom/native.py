"""Native S3 sessions. The server owns keys, upload IDs and completion manifests."""

from django.db import transaction

from . import documents as d
from . import versions
from .models import Upload

CHUNK = 8 * 1024 * 1024


def _session(tenant, token, authorize, *, states=("native",), lock=False):
    rows = Upload.objects.select_related("document")
    if lock:
        rows = rows.select_for_update()
    row = rows.get(document__tenant=tenant, pk=token)
    if authorize(row.document, row) is not True:
        raise PermissionError
    if row.state not in states:
        raise d.Conflict(row.state)
    if row.state in ("stored", "published"):
        d._require_transfer_location(row)
    backend = versions.provider(row.storage)
    if not isinstance(backend, versions.S3):
        raise versions.Unsupported("Configure a versioned S3 alias")
    return row, backend.client, backend.params(row.name)


def begin(tenant, token, *, authorize):
    d._outside()
    with transaction.atomic():
        row, client, params = _session(
            tenant, token, authorize, states=("reserved", "native"), lock=True
        )
        if row.state == "native":
            return
        if not 0 < row.size <= 10000 * CHUNK:
            raise ValueError("Expected 1 to 10000 nonempty parts")
        if (
            client.get_bucket_versioning(Bucket=params["Bucket"]).get("Status")
            != "Enabled"
        ):
            raise versions.Unsupported("Bucket versioning required")
        row.native_id = client.create_multipart_upload(
            **params, ContentType=row.content_type
        )["UploadId"]
        row.state = "native"
        row.save(update_fields=["native_id", "state"])


def put(tenant, token, number, data, *, authorize):
    d._outside()
    row, client, params = _session(tenant, token, authorize)
    if (
        type(number) is not int
        or number < 1
        or type(data) is not bytes
        or not data
        or len(data) != min(CHUNK, row.size - (number - 1) * CHUNK)
    ):
        raise ValueError("Invalid one-based part or length")
    return client.upload_part(
        **params, UploadId=row.native_id, PartNumber=number, Body=data
    )["ETag"]


def _parts(row, client, params):
    pages = client.get_paginator("list_parts").paginate(
        **params, UploadId=row.native_id
    )
    parts = []
    truncated = True
    for page in pages:
        truncated = page.get("IsTruncated", False)
        parts.extend(
            (p["PartNumber"], p["Size"], p["ETag"]) for p in page.get("Parts", [])
        )
    if truncated is not False:
        raise d.Conflict("Incomplete part listing")
    return parts


def status(tenant, token, *, authorize):
    return _parts(*_session(tenant, token, authorize))


def complete(tenant, token, *, authorize):
    d._outside()
    with transaction.atomic():
        row, client, params = _session(
            tenant,
            token,
            authorize,
            states=("native", "stored", "published"),
            lock=True,
        )
        if not row.native_id or row.withdrawn:
            raise d.Conflict("Inactive session")
        if row.state != "native":
            return row.version
        try:
            parts = _parts(row, client, params)
            if len(parts) != (row.size + CHUNK - 1) // CHUNK or any(
                n != i or size != min(CHUNK, row.size - (n - 1) * CHUNK)
                for i, (n, size, _) in enumerate(parts, 1)
            ):
                raise d.Conflict("Missing or invalid parts")
            manifest = [{"PartNumber": n, "ETag": tag} for n, _, tag in parts]
            result = client.complete_multipart_upload(
                **params, UploadId=row.native_id, MultipartUpload={"Parts": manifest}
            )
            row.version = result.get("VersionId")
        except client.exceptions.ClientError as exc:
            if exc.response["Error"]["Code"] != "NoSuchUpload":
                raise
            # Completion may have succeeded before SQL acknowledgement.
            row.version = versions.latest(row.storage, row.name)
            # A later writer may have replaced the head before this retry.
            d._verify(row)
        if not row.version or row.version == "null":
            raise d.Unverified("Unpinned completion")
        row.state = "stored"
        row.save(update_fields=["version", "state"])
        return row.version


def abort(tenant, token, *, authorize):
    d._outside()
    with transaction.atomic():
        row, client, params = _session(tenant, token, authorize, lock=True)
        try:
            client.abort_multipart_upload(**params, UploadId=row.native_id)
        except client.exceptions.ClientError as exc:
            if exc.response["Error"]["Code"] != "NoSuchUpload":
                raise
        row.state = "cancelled"
        row.save(update_fields=["state"])
