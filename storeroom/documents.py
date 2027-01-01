"""Trusted application API. Authorize tenant and document in the caller."""

from hashlib import sha256
from io import BytesIO
from tempfile import TemporaryFile

from django.conf import settings
from django.core.files import File
from django.core.files.storage import storages
from django.db import transaction
from django.utils import timezone
from django.utils.module_loading import import_string

from . import core as _core
from .core._validation import matches_digest as _matches_digest
from .models import Document, Event, Quota, Revision, Upload
from .versions import latest
from .versions import source as object_source


class Conflict(Exception):
    """Stale head, reused intent or incompatible state."""


class LocatorError(Exception):
    """Neither SQL receipt nor placement could be confirmed. Keep details private."""

    def __init__(self, row, name, *, storage=None):
        super().__init__("Storage locator persistence failed")
        self.token = row.pk
        self.storage = storage or row.storage
        self.name = name


class Unverified(Exception):
    """Stored bytes do not match the reservation."""


class VersionMismatch(Unverified):
    """Provider response does not establish the requested version identity."""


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
    authorize=None,
    _restore_source=None,
):
    _outside()
    _core.validate_upload(
        tenant=tenant,
        key=key,
        request=request,
        expected=expected,
        digest=digest,
        size=size,
        storage=storage,
        filename=filename,
        content_type=content_type,
        author=author,
    )
    storages[storage]
    with transaction.atomic():
        quota = (
            Quota.objects.select_for_update().filter(pk=tenant).first()
            if getattr(settings, "STOREROOM_QUOTAS", False)
            else None
        )
        doc, created = Document.objects.select_for_update().get_or_create(
            tenant=tenant, key=key
        )
        intent = dict(
            restore_source=_restore_source,
            expected=expected,
            digest=digest,
            size=size,
            storage=storage,
            filename=filename,
            content_type=content_type,
            author=author,
        )
        old = (
            None
            if created
            else Upload.objects.filter(document=doc, request=request).first()
        )
        if old:
            original = {k: getattr(old, k) for k in intent}
            original["storage"] = old.initial_storage or old.storage
            if _restore_source is not None:
                # Restore has no caller-specified destination. Freeze its derived
                # alias on first reservation, still comparing source and intent.
                intent["storage"] = original["storage"]
            if original != intent:
                raise Conflict("Request reused with different metadata")
            if authorize is not None and authorize(doc, old) is not True:
                raise PermissionError
            return old
        if doc.head != expected:
            raise Conflict("Stale head")
        if quota:
            from .policies import usage

            if usage(tenant)["charged"] + size > quota.limit:
                raise Conflict("Tenant quota exceeded")
        row = Upload(document=doc, request=request, initial_storage=storage, **intent)
        row.name = f"storeroom/{row.pk.hex}"
        if authorize is not None and authorize(doc, row) is not True:
            raise PermissionError
        row.save(force_insert=True)
        return row


def _lookup(tenant, token):
    return Upload.objects.get(document__tenant=tenant, pk=token)


def _require_transfer_location(row):
    # Direct and native uploads use the exclusive reservation key. A version
    # string alone does not identify an object after a placement change.
    if (
        row.name != f"storeroom/{row.pk.hex}"
        or (row.initial_storage and row.storage != row.initial_storage)
        or row.replica_set.filter(storage=row.storage, name=row.name)
        .exclude(version=row.version)
        .exists()
    ):
        raise Conflict("Cannot confirm transfer at changed location")


def write(tenant, token, content):
    _outside()
    row = _lookup(tenant, token)
    if not Upload.objects.filter(pk=row.pk, state="reserved").update(state="writing"):
        raise Conflict("Already attempted. Verify or cancel this upload.")
    _store(row, content)


def _store(row, content):
    actual = storages[row.storage].save(row.name, content)
    # A backend may allocate another name. Preserve it even on cancellation.
    if actual != row.name:
        attempt = Upload.objects.filter(
            pk=row.pk,
            name=row.name,
            storage=row.storage,
            state__in=("writing", "cancelled"),
        )
        # Independent autocommit receipt survives failure of the name update.
        try:
            if not attempt.update(pending_name=actual):
                raise LocatorError(row, actual)
        except Exception:
            # Even a failed receipt acknowledgement may have committed.
            try:
                if not attempt.update(name=actual, pending_name=""):
                    raise LocatorError(row, actual)
            except Exception:
                raise LocatorError(row, actual) from None
        else:
            if not attempt.filter(pending_name=actual).update(
                name=actual, pending_name=""
            ):
                raise Conflict("Storage locator changed")
    version = latest(row.storage, actual)
    Upload.objects.filter(pk=row.pk, state="writing").update(
        state="stored", version=version
    )


def cancel(tenant, token):
    row = _lookup(tenant, token)
    if (
        not Upload.objects.filter(pk=row.pk)
        .exclude(state__in=("published", "native"))
        .update(state="cancelled")
    ):
        raise Conflict("Published or requires native.abort")


def _verify(row, out=None):
    total = 0
    checksum = sha256()
    with object_source(row) as source:
        readinto = getattr(source, "readinto", None)
        buffer = (
            memoryview(bytearray(min(row.size + 1, 256 * 1024)))
            if callable(readinto)
            and (type(source).__module__ == "_io" or type(source) is File)
            else None
        )

        def block():
            if buffer is None:
                return source.read(256 * 1024)
            count = readinto(buffer)
            if type(count) is not int or not 0 <= count <= len(buffer):
                raise Unverified("Invalid read count")
            return buffer[:count]

        while data := block():
            total += len(data)
            if total > row.size:
                raise Unverified("Unexpected size")
            checksum.update(data)
            if out is not None:
                out.write(data)
    if not _matches_digest(row.size, row.digest, total, checksum.hexdigest()):
        raise Unverified("Content mismatch")


def finalize(tenant, token, *, authorize):
    """Also recover a completed write after loss of its acknowledgment."""
    row = _lookup(tenant, token)
    return _publish(tenant, row, _check_publication(row), authorize)


def _check_publication(row):
    token = row.pk
    if row.pending_name or row.state not in ("writing", "stored", "published"):
        raise Conflict(row.state)
    version = row.version
    if row.state == "writing":
        row.version = latest(row.storage, row.name)
    scanner = getattr(settings, "STOREROOM_SCANNER", None)
    if scanner is not None and row.state != "published":
        if isinstance(scanner, str):
            scanner = import_string(scanner)
        with _snapshot(row) as stream:
            verdict = scanner(stream)
        if verdict is not True:
            if verdict is False:
                Upload.objects.filter(pk=token, state__in=["stored", "writing"]).update(
                    state="quarantined"
                )
            raise Unverified("Scanner did not approve")
    else:
        _verify(row)
    return version


def finalize_many(tenant, tokens, *, authorize):
    """Atomic publication, stable lock ordering, results in caller order."""
    from uuid import UUID

    _outside()
    tokens = [UUID(str(token)) for token in tokens]
    rows = list(
        Upload.objects.filter(document__tenant=tenant, pk__in=tokens).order_by(
            "document_id", "pk"
        )
    )
    if len(rows) != len(tokens):
        raise Conflict("Unknown or duplicate upload")
    checked = [(row, _check_publication(row)) for row in rows]
    with transaction.atomic():
        results = {
            row.pk: _publish(tenant, row, version, authorize)
            for row, version in checked
        }
        return [results[token] for token in tokens]


def _publish(tenant, row, version, authorize):
    from .protection import require_clearance

    require_clearance(tenant)
    token = row.pk
    with transaction.atomic():
        doc = Document.objects.select_for_update().get(
            pk=row.document_id, tenant=tenant
        )
        current = Upload.objects.select_for_update().get(pk=token, document=doc)
        if (
            current.pending_name
            or current.name != row.name
            or current.storage != row.storage
            or current.state not in ("writing", "stored", "published")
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
        if getattr(settings, "STOREROOM_OUTBOX", False):
            Event.objects.create(revision=revision, available=timezone.now())
        return revision


def open_revision(tenant, key, number):
    """Return a verified snapshot. Close it with a with statement."""
    return _snapshot(_revision(tenant, key, number))


def _revision(tenant, key, number):
    try:
        return Upload.objects.only("name", "size", "digest", "version", "storage").get(
            document__tenant=tenant,
            document__key=key,
            revision__number=number,
            withdrawn=None,
            state="published",
        )
    except Upload.DoesNotExist:
        raise Revision.DoesNotExist from None


def read_bytes(tenant, key, number, *, limit=8 * 1024 * 1024):
    """Verify in memory before returning. Limit is an explicit per-call RAM budget."""
    if type(limit) is not int or limit < 0:
        raise ValueError("Expected a nonnegative byte limit")
    row = _revision(tenant, key, number)
    if row.size > limit:
        raise ValueError("Revision exceeds memory budget")
    with object_source(row) as stream:
        data = stream.read(row.size + 1)
        if len(data) < row.size:
            blocks = BytesIO()
            blocks.write(data)
            remaining = row.size - len(data)
            while remaining and (block := stream.read(remaining)):
                if len(block) > remaining:
                    raise Unverified("Unexpected size")
                blocks.write(block)
                remaining -= len(block)
            data = blocks.getvalue()
        if (
            len(data) != row.size
            or stream.read(1)
            or not _core.matches_content(data, size=row.size, digest=row.digest)
        ):
            raise Unverified("Content mismatch")
    return data


def _snapshot(row):
    out = BytesIO() if row.size <= 1024 * 1024 else TemporaryFile()
    try:
        _verify(row, out)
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
