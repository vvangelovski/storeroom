"""Deterministic checks shared by the standalone and Django APIs."""

import re
from hashlib import sha256

from .content import ContentId


def identifiers(*values: str) -> None:
    for value in values:
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > 128
            or "\0" in value
        ):
            raise ValueError("Invalid identifier")


def validate_upload(
    *,
    tenant: str,
    key: str,
    request: str,
    expected: int,
    digest: str,
    size: int,
    storage: str = "default",
    filename: str = "",
    content_type: str = "application/octet-stream",
    author: str = "",
) -> None:
    """Check a reservation without resolving storage or authorizing a request."""
    identifiers(tenant, key, request, storage)
    try:
        ContentId(size, digest)
    except ValueError as exc:
        raise ValueError("Invalid upload metadata") from exc
    if type(expected) is not int or expected < 0:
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


def matches_digest(
    size: int, digest: str, actual_size: int, actual_digest: str
) -> bool:
    return type(size) is int and actual_size == size and actual_digest == digest


def matches_content(data: bytes, *, size: int, digest: str) -> bool:
    """Compare complete bytes with a trusted size and SHA-256 hex digest."""
    return matches_digest(size, digest, len(data), sha256(data).hexdigest())
