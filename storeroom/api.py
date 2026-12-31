"""High-level API for trusted Django application code."""

from hashlib import sha256
from tempfile import TemporaryFile

from asgiref.sync import sync_to_async
from django.core.files import File

from . import documents as d


def publish(
    tenant,
    key,
    source,
    *,
    request,
    expected,
    authorize,
    storage="default",
    filename="",
    author="",
    content_type="application/octet-stream",
):
    """Snapshot a file-like stream from its current position. Caller owns it."""
    d._outside()
    if not callable(authorize):
        raise PermissionError
    with TemporaryFile() as tmp:
        checksum = sha256()
        while block := source.read(256 * 1024):
            checksum.update(block)
            tmp.write(block)
        row = d.reserve(
            tenant=tenant,
            key=key,
            request=request,
            expected=expected,
            size=tmp.tell(),
            digest=checksum.hexdigest(),
            storage=storage,
            filename=filename,
            author=author,
            content_type=content_type,
            authorize=authorize,
        )
        if row.state == "reserved":
            tmp.seek(0)
            d.write(tenant, row.pk, File(tmp))
        return d.finalize(tenant, row.pk, authorize=authorize)


def import_file(
    field_file, *, tenant, key, request, expected, authorize, apply=False, **kwargs
):
    """Preview by default. Never rename, mutate or delete a FileField source."""
    if not field_file:
        raise ValueError("Empty FileField")
    if not apply:
        return {"name": field_file.name, "size": field_file.size, "key": key}
    with field_file.storage.open(field_file.name, "rb") as source:
        return publish(
            tenant,
            key,
            source,
            request=request,
            expected=expected,
            authorize=authorize,
            filename=field_file.name.rsplit("/", 1)[-1],
            **kwargs,
        )


apublish = sync_to_async(publish, thread_sensitive=True)


async def chunks(tenant, key, number, *, size=65536):
    if type(size) is not int or not 1 <= size <= 4194304:
        raise ValueError("Invalid block size")
    stream = await sync_to_async(d.open_revision)(tenant, key, number)
    try:
        read = sync_to_async(stream.read)
        while block := await read(size):
            yield block
    finally:
        await sync_to_async(stream.close)()


def restore(revision, *, expected, request, authorize, author=""):
    """Append a verified historical snapshot. Caller must authorize source access."""
    d._outside()
    if not callable(authorize):
        raise PermissionError
    current = d.Revision.objects.select_related("document", "upload").get(
        pk=revision.pk,
        document_id=revision.document_id,
        number=revision.number,
        upload_id=revision.upload_id,
    )
    doc, row = current.document, current.upload
    with doc.open(current.number) as source:
        target = d.reserve(
            tenant=doc.tenant,
            key=doc.key,
            request=request,
            expected=expected,
            authorize=authorize,
            author=author,
            filename=row.filename,
            content_type=row.content_type,
            storage=row.storage,
            digest=row.digest,
            size=row.size,
            _restore_source=row.pk,
        )
        if target.state == "reserved":
            d.write(doc.tenant, target.pk, File(source))
        return d.finalize(doc.tenant, target.pk, authorize=authorize)
