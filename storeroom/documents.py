"""Trusted application API. Authorize tenant and document in the caller."""

from hashlib import sha256
import re
from tempfile import SpooledTemporaryFile
from django.core.files.storage import storages
from django.db import transaction
from .versions import latest, source as object_source
from .models import Document, Upload, Revision


class Conflict(Exception):
    """Stale head, reused intent or incompatible state."""


class Unverified(Exception):
    """Stored bytes do not match the reservation."""


class MissingObject(Unverified):
    """A reserved key was absent at verification time."""


def _outside():
    if not transaction.get_autocommit():
        raise RuntimeError("Reserve and write outside application transactions")


def reserve(
    *,
    tenant,
    key,
    request,
    expected,
    digest,
    size,
    storage="default",
    filename="",
    content_type="application/octet-stream",
    author="",
):
    _outside()
    for value in (tenant, key, request, storage):
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > 128
            or "\0" in value
        ):
            raise ValueError("Invalid identifier")
    if (
        type(expected) != int
        or expected < 0
        or type(size) != int
        or size < 0
        or not re.fullmatch("[a-f0-9]{64}", digest)
    ):
        raise ValueError("Invalid upload metadata")
    if (
        not isinstance(filename, str)
        or len(filename) > 255
        or filename in (".", "..")
        or not isinstance(author, str)
        or len(author) > 128
        or any(ord(c) < 32 or ord(c) == 127 for c in filename + author)
        or "/" in filename
        or chr(92) in filename
        or not isinstance(content_type, str)
        or len(content_type) > 128
        or not re.fullmatch(
            r"[a-zA-Z0-9][a-zA-Z0-9.+_-]*/[a-zA-Z0-9][a-zA-Z0-9.+_-]*", content_type
        )
    ):
        raise ValueError("Invalid revision metadata")
    storages[storage]
    with transaction.atomic():
        doc, _ = Document.objects.select_for_update().get_or_create(
            tenant=tenant, key=key
        )
        intent = dict(
            expected=expected,
            digest=digest,
            size=size,
            storage=storage,
            filename=filename,
            content_type=content_type,
            author=author,
        )
        old = Upload.objects.filter(document=doc, request=request).first()
        if old:
            if any(getattr(old, k) != v for k, v in intent.items()):
                raise Conflict("Request reused with different metadata")
            return old
        if doc.head != expected:
            raise Conflict("Stale head")
        row = Upload(document=doc, request=request, **intent)
        row.name = f"storeroom/{row.pk.hex}"
        row.save(force_insert=True)
        return row


def _lookup(tenant, token):
    return Upload.objects.get(document__tenant=tenant, pk=token)


def write(tenant, token, content):
    _outside()
    row = _lookup(tenant, token)
    if not Upload.objects.filter(pk=row.pk, state="reserved").update(state="writing"):
        raise Conflict("Already attempted. Verify or cancel this upload.")
    actual = storages[row.storage].save(row.name, content)
    # A backend may allocate another name. Preserve it even on cancellation.
    Upload.objects.filter(pk=row.pk, state="writing").update(name=actual)
    version = latest(row.storage, actual)
    Upload.objects.filter(pk=row.pk, state="writing").update(
        state="stored", version=version
    )


def cancel(tenant, token):
    row = _lookup(tenant, token)
    if (
        not Upload.objects.filter(pk=row.pk)
        .exclude(state="published")
        .update(state="cancelled")
    ):
        raise Conflict("Already published")


def _verify(row, out=None):
    total = 0
    checksum = sha256()
    with object_source(row) as source:
        while data := source.read(65536):
            total += len(data)
            if total > row.size:
                raise Unverified("Unexpected size")
            checksum.update(data)
            if out is not None:
                out.write(data)
    if total != row.size or checksum.hexdigest() != row.digest:
        raise Unverified("Content mismatch")


def finalize(tenant, token, *, authorize):
    """Also recover a completed write after loss of its acknowledgment."""
    row = _lookup(tenant, token)
    if row.state not in ("writing", "stored", "published"):
        raise Conflict(row.state)
    version = row.version
    if row.state == "writing":
        row.version = latest(row.storage, row.name)
    _verify(row)
    with transaction.atomic():
        doc = Document.objects.select_for_update().get(
            pk=row.document_id, tenant=tenant
        )
        current = Upload.objects.select_for_update().get(pk=token, document=doc)
        if (
            current.name != row.name
            or current.state == "cancelled"
            or current.withdrawn
            or (current.version != version and current.version != row.version)
        ):
            raise Conflict("Upload changed")
        if authorize(doc, current) is not True:
            raise PermissionError("Publication denied")
        if current.state == "published":
            return current.revision
        if doc.head != current.expected:
            raise Conflict("Stale head")
        doc.head += 1
        doc.save(update_fields=["head"])
        revision = Revision.objects.create(
            document=doc, number=doc.head, upload=current
        )
        current.state = "published"
        current.version = row.version
        current.save(update_fields=["state", "version"])
        return revision


def open_revision(tenant, key, number):
    """Return a verified snapshot. Close it with a with statement."""
    rev = Revision.objects.select_related("upload").get(
        document__tenant=tenant,
        document__key=key,
        number=number,
        upload__withdrawn=None,
    )
    out = SpooledTemporaryFile(max_size=1024 * 1024)
    try:
        _verify(rev.upload, out)
        out.seek(0)
        return out
    except BaseException:
        out.close()
        raise


def import_attachment(tenant, token, attachment):
    """Copy an already authorized, completed django-attachments-framework object."""
    if attachment.is_deleted or not attachment.is_upload_completed:
        raise ValueError("Expected an active attachment")
    with attachment.file.open("rb") as source:
        write(tenant, token, source)
