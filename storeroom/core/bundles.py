"""Small single-writer bundles on private local storage."""

import json
import os
import re
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import BinaryIO, Self

from . import Conflict, Document, Unverified
from ._validation import identifiers
from .content import ContentId

_MAX = 1024 * 1024


def _name(name: str) -> None:
    if (
        type(name) is not str
        or not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,119}", name)
        or name.endswith(".")
        or re.fullmatch(r"con|prn|aux|nul|com[0-9]|lpt[0-9]", name.split(".")[0])
    ):
        raise ValueError("Unsafe bundle entry name")


@dataclass(frozen=True, slots=True)
class Entry:
    name: str
    content: ContentId
    key: str | None = None
    revision: int | None = None

    def __post_init__(self) -> None:
        _name(self.name)
        if not isinstance(self.content, ContentId):
            raise ValueError("Missing content identity")
        if self.key is not None or self.revision is not None:
            if self.key is None or type(self.revision) is not int or self.revision < 1:
                raise ValueError("Invalid revision pin")
            identifiers(self.key)


@dataclass(frozen=True, slots=True)
class Manifest:
    tenant: str
    entries: tuple[Entry, ...] = ()

    def __post_init__(self) -> None:
        identifiers(self.tenant)
        if type(self.entries) is not tuple or not all(
            isinstance(e, Entry) for e in self.entries
        ):
            raise ValueError("Expected bundle entries")
        if len({e.name for e in self.entries}) != len(self.entries):
            raise Conflict("Duplicate entry")

    def encode(self) -> bytes:
        rows = [
            [e.name, e.content.size, e.content.digest, e.key, e.revision]
            for e in self.entries
        ]
        raw = json.dumps([1, self.tenant, rows], separators=(",", ":")).encode()
        if len(raw) > _MAX:
            raise ValueError("Manifest too large")
        return raw

    @classmethod
    def decode(cls, raw: bytes) -> Self:
        if len(raw) > _MAX:
            raise ValueError("Manifest too large")
        try:
            version, tenant, rows = json.loads(raw)
            result = cls(
                tenant, tuple(Entry(n, ContentId(s, d), k, r) for n, s, d, k, r in rows)
            )
            if version == 1 and result.encode() == raw:
                return result
        except (TypeError, ValueError, Conflict, RecursionError) as exc:
            raise ValueError("Invalid bundle manifest") from exc
        raise ValueError("Unsupported bundle encoding")

    @property
    def receipt(self) -> ContentId:
        return ContentId.from_bytes(self.encode())


def _check(actual: ContentId, expected: ContentId) -> None:
    if actual != expected:
        raise Unverified("Bundle content mismatch")


def _file(root: Path, name: str) -> Path:
    path = root / name
    if root.is_symlink() or path.is_symlink() or (path.exists() and not path.is_file()):
        raise Unverified("Unsafe bundle path")
    return path


def _load(root: Path, tenant: str, *, published: bool) -> Manifest:
    path = _file(root, "published" if published else "draft")
    if path.exists() and (
        _file(root, "aborted").exists()
        or _file(root, "draft" if published else "published").exists()
    ):
        raise Unverified("Conflicting bundle states")
    with path.open("rb") as source:
        header = source.read(64)
        raw = source.read(_MAX + 1)
    if header != ContentId.from_bytes(raw).digest.encode():
        raise Unverified("Damaged manifest")
    manifest = Manifest.decode(raw)
    if manifest.tenant != tenant:
        raise LookupError("Unknown bundle")
    return manifest


def _save(root: Path, manifest: Manifest) -> None:
    raw = manifest.encode()
    with NamedTemporaryFile(dir=root, delete=False) as out:
        out.write(ContentId.from_bytes(raw).digest.encode() + raw)
    os.replace(out.name, root / "draft")


def _verify(root: Path, manifest: Manifest) -> None:
    if not manifest.entries:
        raise ValueError("Empty bundle")
    for entry in manifest.entries:
        with _file(root, entry.content.digest).open("rb") as source:
            _check(ContentId.from_stream(source), entry.content)


@dataclass(frozen=True, slots=True)
class Draft:
    root: Path
    tenant: str

    @classmethod
    def create(cls, root: Path | str, tenant: str) -> Self:
        manifest = Manifest(tenant)
        path = Path(root)
        path.mkdir(mode=0o700)
        _save(path, manifest)
        return cls(path, tenant)

    @property
    def manifest(self) -> Manifest:
        return _load(self.root, self.tenant, published=False)

    def stage(self, name: str, source: BinaryIO) -> Entry:
        return self._add(name, source, None, None)

    def pin(self, name: str, document: Document, revision: int) -> Entry:
        if document.tenant != self.tenant:
            raise LookupError("Wrong tenant")
        return self._add(name, BytesIO(document.read(revision)), document.key, revision)

    def _add(
        self,
        name: str,
        source: BinaryIO,
        key: str | None,
        revision: int | None,
        expected: ContentId | None = None,
    ) -> Entry:
        _name(name)
        before = self.manifest
        if any(e.name == name for e in before.entries):
            raise Conflict("Duplicate entry")
        with TemporaryDirectory(dir=self.root) as scratch:
            temp = Path(scratch) / "data"
            with temp.open("xb") as out:
                content = ContentId._copy(
                    source, out, limit=None if expected is None else expected.size
                )
            if expected is not None:
                _check(content, expected)
            entry = Entry(name, content, key, revision)
            after = Manifest(self.tenant, (*before.entries, entry))
            if self.manifest != before:
                raise Conflict("Draft changed")
            target = _file(self.root, content.digest)
            if target.exists():
                with target.open("rb") as existing:
                    _check(ContentId.from_stream(existing), content)
            else:
                temp.rename(target)
            _save(self.root, after)
            return entry

    def publish(self) -> "Snapshot":
        manifest = self.manifest
        _verify(self.root, manifest)
        (self.root / "draft").rename(self.root / "published")
        return Snapshot(self.root, manifest)

    @classmethod
    def resume(cls, root: Path | str, tenant: str) -> Self:
        draft = cls(Path(root), tenant)
        if draft.manifest.entries:
            _verify(draft.root, draft.manifest)
        return draft

    def abort(self) -> None:
        manifest = self.manifest
        (self.root / "draft").rename(self.root / "aborted")
        for entry in manifest.entries:
            (self.root / entry.content.digest).unlink(missing_ok=True)


@dataclass(frozen=True, slots=True)
class Snapshot:
    root: Path
    manifest: Manifest

    @classmethod
    def open(cls, root: Path | str, tenant: str, receipt: ContentId) -> Self:
        path = Path(root)
        manifest = _load(path, tenant, published=True)
        _check(manifest.receipt, receipt)
        _verify(path, manifest)
        return cls(path, manifest)

    def read(self, name: str) -> bytes:
        for entry in self.manifest.entries:
            if entry.name == name:
                data = _file(self.root, entry.content.digest).read_bytes()
                _check(ContentId.from_bytes(data), entry.content)
                return data
        raise LookupError("Unknown entry")

    def export(self, target: BinaryIO) -> None:
        raw = self.manifest.encode()
        if target.write(raw) != len(raw):
            raise OSError("Short write")
        for entry in self.manifest.entries:
            with _file(self.root, entry.content.digest).open("rb") as source:
                _check(ContentId._copy(source, target), entry.content)

    @classmethod
    def from_export(
        cls, root: Path | str, tenant: str, receipt: ContentId, source: BinaryIO
    ) -> "Snapshot":
        if receipt.size > _MAX:
            raise ValueError("Manifest too large")
        buffer = BytesIO()
        _check(ContentId._copy(source, buffer, limit=receipt.size), receipt)
        manifest = Manifest.decode(buffer.getvalue())
        if tenant != manifest.tenant:
            raise LookupError("Wrong tenant")
        draft = Draft.create(root, tenant)
        try:
            for e in manifest.entries:
                draft._add(e.name, source, e.key, e.revision, e.content)
            if source.read(1) != b"":
                raise Unverified("Trailing bundle data")
            _check(draft.manifest.receipt, receipt)
            return draft.publish()
        except Exception:
            draft.abort()
            raise
