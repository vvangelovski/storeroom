"""Resumable, immutable SQL staging for any Django storage."""

from hashlib import sha256
from tempfile import TemporaryFile

from django.conf import settings
from django.core.files import File
from django.db import transaction

from . import documents as d
from .models import Part, Upload
from .stage import backend

CHUNK = 4 * 1024 * 1024


def _pending(tenant, token, authorize, *, lock=False):
    rows = Upload.objects.select_related("document")
    if lock:
        rows = rows.select_for_update()
    row = rows.get(document__tenant=tenant, pk=token)
    if authorize(row.document, row) is not True:
        raise PermissionError
    if row.state not in ("reserved", "staging"):
        raise d.Conflict(row.state)
    return row


def put(tenant, token, number, data, *, digest, authorize):
    """Return True for a new part and False on identical replay."""
    d._outside()
    if (
        type(number) is not int
        or number < 0
        or type(data) is not bytes
        or not 0 < len(data) <= CHUNK
    ):
        raise ValueError("Expected a zero-based index and 1 to 4194304 bytes")
    if sha256(data).hexdigest() != digest:
        raise d.Unverified("Part digest mismatch")
    with transaction.atomic():
        row = _pending(tenant, token, authorize, lock=True)
        if len(data) != min(CHUNK, row.size - number * CHUNK):
            raise ValueError("Part outside reservation or wrong length")
        if row.state == "reserved":
            row.state = "staging"
            row.save(update_fields=["state"])
        part = Part.objects.only("digest").filter(upload=row, number=number).first()
        if part:
            if part.digest != digest:
                raise d.Conflict("Part is immutable")
            return False
        stage = getattr(settings, "STOREROOM_STAGE", "")
        locator = backend(stage).put(data) if stage else ""
        Part.objects.create(
            upload=row,
            number=number,
            digest=digest,
            stage=stage,
            locator=locator,
            data=b"" if stage else data,
        )
        return True


def status(tenant, token, *, authorize):
    row = _pending(tenant, token, authorize)
    return {
        "count": (row.size + CHUNK - 1) // CHUNK,
        "received": list(
            row.part_set.order_by("number").values_list("number", "digest")
        ),
    }


def assemble(tenant, token, *, authorize):
    """Check every byte before claiming the single storage write."""
    d._outside()
    row = _pending(tenant, token, authorize)
    checksum = sha256()
    with TemporaryFile() as out:
        parts = row.part_set.order_by("number")
        for expected, part in enumerate(parts.iterator(chunk_size=1)):
            if expected != part.number:
                raise d.Conflict("Missing part")
            data = backend(part.stage).read(part.locator) if part.stage else part.data
            if len(data) != min(CHUNK, row.size - expected * CHUNK):
                raise d.Unverified("Damaged part")
            checksum.update(data)
            out.write(data)
            # Release external stage bytes before reading the next part.
            del data
        if out.tell() != row.size:
            raise d.Conflict("Incomplete upload")
        if checksum.hexdigest() != row.digest:
            raise d.Unverified("Assembly digest mismatch")
        out.seek(0)
        with transaction.atomic():
            current = _pending(tenant, token, authorize, lock=True)
            current.state = "writing"
            current.save(update_fields=["state"])
        d._store(row, File(out))
