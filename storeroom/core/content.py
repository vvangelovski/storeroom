"""Exact byte identities for local snapshots and binary streams."""

import re
from dataclasses import dataclass
from hashlib import sha256
from typing import BinaryIO, Self


@dataclass(frozen=True, slots=True)
class ContentId:
    size: int
    digest: str

    def __post_init__(self) -> None:
        if (
            type(self.size) is not int
            or self.size < 0
            or not isinstance(self.digest, str)
            or not re.fullmatch("[a-f0-9]{64}", self.digest)
        ):
            raise ValueError("Invalid byte count or SHA-256 digest")

    @classmethod
    def from_bytes(cls, data: bytes) -> Self:
        if type(data) is not bytes:
            raise TypeError("Expected immutable bytes")
        return cls(len(data), sha256(data).hexdigest())

    @classmethod
    def from_stream(cls, stream: BinaryIO, *, chunk_size: int = 65536) -> Self:
        """Hash from the current position through EOF without closing the stream."""
        if type(chunk_size) is not int or chunk_size <= 0:
            raise ValueError("Expected a positive chunk size")
        return cls._copy(stream, None, chunk_size)

    @classmethod
    def _copy(
        cls,
        stream: BinaryIO,
        target: BinaryIO | None,
        chunk_size: int = 65536,
        *,
        limit: int | None = None,
    ) -> Self:
        digest = sha256()
        size = 0
        while True:
            count = chunk_size if limit is None else min(chunk_size, limit - size)
            chunk = stream.read(count) if count else b""
            if type(chunk) is not bytes:
                raise TypeError("Expected a blocking binary stream")
            if not chunk:
                return cls(size, digest.hexdigest())
            if len(chunk) > count:
                raise ValueError("Oversized stream read")
            if target is not None and target.write(chunk) != len(chunk):
                raise OSError("Short write")
            digest.update(chunk)
            size += len(chunk)
