"""Trusted callers only. Never accept bucket names or object keys from the client."""

from .documents import (
    Conflict,
    Unverified,
    _lookup,
    _outside,
    _require_transfer_location,
    _verify,
)
from .models import Upload
from .versions import feature, latest


def put_url(tenant, token, *, authorize, seconds=300):
    _outside()
    row = _lookup(tenant, token)
    if authorize(row.document, row) is not True:
        raise PermissionError
    if type(seconds) is not int or not 1 <= seconds <= 900:
        raise ValueError("Expected 1 to 900 seconds")
    if row.state != "reserved":
        raise Conflict("No longer pending")
    return feature(row.storage, "presign")(row.name, row.size, seconds)


def adopt(tenant, token, *, authorize, version=None):
    """Verify an external write and bind it to this intent. Publication is separate."""
    _outside()
    row = _lookup(tenant, token)
    if authorize(row.document, row) is not True:
        raise PermissionError
    if row.withdrawn or row.state not in ("reserved", "stored", "published"):
        raise Conflict("Cannot adopt this upload")
    if row.state != "reserved":
        _require_transfer_location(row)
        if not row.version or (version is not None and row.version != version):
            raise Conflict("Different stored version")
        return row
    row.version = latest(row.storage, row.name) if version is None else version
    if not isinstance(row.version, str) or not row.version or row.version == "null":
        raise Unverified("A fixed version is required")
    feature(row.storage, "read")
    _verify(row)
    if not Upload.objects.filter(pk=row.pk, state="reserved").update(
        state="stored", version=row.version
    ):
        raise Conflict("Upload changed")
    row.state = "stored"
    return row
