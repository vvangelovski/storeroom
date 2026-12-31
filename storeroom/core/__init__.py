"""Framework-free revision values and checks. Callers own access and persistence."""

from dataclasses import dataclass, field
from hashlib import sha256

from .. import evidence as evidence
from ..outbox import publication_key as publication_key
from ._validation import identifiers
from ._validation import matches_content as matches_content
from ._validation import validate_upload as validate_upload

__all__ = [
    "Conflict",
    "Document",
    "Unverified",
    "evidence",
    "matches_content",
    "publication_key",
    "validate_upload",
]


class Conflict(Exception):
    """Stale head or a request reused with a different intent."""


class Unverified(Exception):
    """The snapshot no longer agrees with its content receipt."""


@dataclass(frozen=True, slots=True)
class _Revision:
    request: str
    source: int | None
    size: int
    digest: str
    data: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class Document:
    """One immutable history for small, caller-authorized byte snapshots."""

    tenant: str
    key: str
    _rows: tuple[_Revision, ...] = field(default=(), init=False, repr=False)

    def __post_init__(self) -> None:
        identifiers(self.tenant, self.key)

    @property
    def head(self) -> int:
        return len(self._rows)

    def history(self) -> range:
        """Revision numbers, newest first."""
        return range(self.head, 0, -1)

    def read(self, number: int) -> bytes:
        """Verify the complete snapshot before returning its bytes."""
        if type(number) is not int or not 1 <= number <= self.head:
            raise LookupError("Unknown revision")
        row = self._rows[number - 1]
        if not matches_content(row.data, size=row.size, digest=row.digest):
            raise Unverified("Content mismatch")
        return row.data

    def publish(
        self, data: bytes, *, request: str, expected: int
    ) -> tuple["Document", int]:
        """Return the resulting history and assigned or previously issued number."""
        return self._append(data, request, expected, None)

    def restore(
        self, number: int, *, request: str, expected: int
    ) -> tuple["Document", int]:
        """Append a verified copy, keeping the source revision in the intent."""
        return self._append(self.read(number), request, expected, number)

    def _append(
        self, data: bytes, request: str, expected: int, source: int | None
    ) -> tuple["Document", int]:
        if type(data) is not bytes:
            raise TypeError("Expected immutable bytes")
        row = _Revision(request, source, len(data), sha256(data).hexdigest(), data)
        validate_upload(
            tenant=self.tenant,
            key=self.key,
            request=request,
            expected=expected,
            digest=row.digest,
            size=row.size,
        )
        for index, old in enumerate(self._rows):
            if old.request == request:
                if index != expected or old != row:
                    raise Conflict("Request reused with different metadata")
                return self, index + 1
        if expected != self.head:
            raise Conflict("Stale head")
        result = Document(self.tenant, self.key)
        object.__setattr__(result, "_rows", (*self._rows, row))
        return result, expected + 1
