"""Small local histories. The caller authorizes every operation and owns the root."""

import os
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import BinaryIO, Protocol, Self
from uuid import uuid4

from . import Document, Unverified, _Revision, matches_content
from ._validation import identifiers
from .content import ContentId


class Repository(Protocol):
    """Load a snapshot or atomically append and return its assigned number."""

    def load(self, tenant: str, key: str) -> Document: ...
    def publish(
        self, tenant: str, key: str, data: bytes, *, request: str, expected: int
    ) -> int: ...
    def restore(
        self, tenant: str, key: str, number: int, *, request: str, expected: int
    ) -> int: ...


class SchemaError(Exception):
    """Unexpected database identity or version."""


def _check_database(path: Path) -> None:
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise SchemaError("Expected a private database file")


_APP = 0x53544F52
_SCHEMA = """CREATE TABLE revisions(
    tenant TEXT NOT NULL, name TEXT NOT NULL, number INTEGER NOT NULL CHECK(number>0),
    request TEXT NOT NULL, source INTEGER CHECK(source>0 AND source<number),
    size INTEGER NOT NULL CHECK(size>=0), digest TEXT NOT NULL, {storage}
    PRIMARY KEY(tenant,name,number), UNIQUE(tenant,name,request)
)"""


def _version(db: sqlite3.Connection) -> int:
    (app,) = db.execute("PRAGMA application_id").fetchone()
    (version,) = db.execute("PRAGMA user_version").fetchone()
    if app != _APP or version not in (1, 2, 3):
        raise SchemaError("Unknown Storeroom database or schema")
    return int(version)


def _upgrade(db: sqlite3.Connection) -> None:
    db.execute(
        "CREATE INDEX restore_sources ON revisions(tenant,name,source) WHERE source IS NOT NULL"
    )
    db.execute("PRAGMA user_version=2")


def _create_shared(db: sqlite3.Connection) -> None:
    db.execute("""CREATE TABLE blobs(
        tenant TEXT NOT NULL, size INTEGER NOT NULL, digest TEXT NOT NULL,
        file TEXT NOT NULL UNIQUE, quarantined INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(tenant,size,digest))""")
    db.execute("""CREATE TABLE retired(
        tenant TEXT NOT NULL, size INTEGER NOT NULL, digest TEXT NOT NULL,
        file TEXT PRIMARY KEY)""")
    db.execute(
        _SCHEMA.format(
            storage="""FOREIGN KEY(tenant,size,digest)
        REFERENCES blobs(tenant,size,digest),"""
        )
    )
    db.execute("CREATE INDEX refs ON revisions(tenant,size,digest)")
    _upgrade(db)
    db.execute("PRAGMA user_version=3")


def _scope(
    db: sqlite3.Connection, tenant: str, identity: ContentId
) -> tuple[str, int, str]:
    identifiers(tenant)
    if _version(db) != 3:
        raise SchemaError("Requires a deduplicating repository")
    return tenant, identity.size, identity.digest


_MATCH = "tenant=? AND size=? AND digest=?"


class LocalRepository:
    """A trusted private directory on a local filesystem with SQLite locking."""

    @classmethod
    def create(cls, root: str | Path, *, deduplicate: bool = False) -> Self:
        if type(deduplicate) is not bool:
            raise TypeError("Expected boolean deduplicate")
        path = Path(root)
        path.mkdir(mode=0o700)
        (path / "files").mkdir(mode=0o700)
        with closing(sqlite3.connect(path / "index.sqlite3", autocommit=True)) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(f"PRAGMA application_id={_APP}")
            if deduplicate:
                _create_shared(db)
            else:
                db.execute(_SCHEMA.format(storage="file TEXT NOT NULL UNIQUE,"))
                _upgrade(db)
            db.execute("COMMIT")
        return cls(path)

    def __init__(self, root: str | Path):
        self._root = Path(root).absolute()
        self._files = self._root / "files"
        self._index = self._root / "index.sqlite3"
        with self._transaction():
            pass

    @contextmanager
    def _transaction(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        _check_database(self._index)
        if (
            self._root.is_symlink()
            or self._files.is_symlink()
            or not self._files.is_dir()
        ):
            raise SchemaError("Expected private files directory and local index")
        with closing(
            sqlite3.connect(
                self._index.as_uri() + "?mode=rw", uri=True, autocommit=True
            )
        ) as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            _version(db)
            yield db
            db.execute("COMMIT")
            # Closing without COMMIT on an exception rolls the transaction back.

    @property
    def version(self) -> int:
        with self._transaction() as db:
            return _version(db)

    def migrate(self, target: int) -> None:
        """Switch between the original table and its indexed layout."""
        if type(target) is not int or target not in (1, 2):
            raise ValueError("Expected schema 1 or 2")
        with self._transaction(write=True) as db:
            if _version(db) == 3:
                raise SchemaError("Cannot downgrade shared files")
            if target == _version(db):
                return
            if target == 2:
                _upgrade(db)
            else:
                db.execute("DROP INDEX restore_sources")
                db.execute("PRAGMA user_version=1")

    def _write_bytes(self, stream: BinaryIO, data: bytes) -> int:
        return stream.write(data)

    def _write(self, data: bytes) -> str:
        name = uuid4().hex
        with (self._files / name).open("xb") as stream:
            if self._write_bytes(stream, data) != len(data):
                raise OSError("Incomplete revision write")
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == "posix":
            fd = os.open(self._files, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        return name

    def _path(self, name: str) -> Path:
        if not isinstance(name, str) or not re.fullmatch("[0-9a-f]{32}", name):
            raise Unverified("Invalid filename")
        path = self._files / name
        if path.is_symlink() or not path.is_file():
            raise Unverified("Missing or unsafe snapshot")
        return path

    def _read(self, name: str, size: int, digest: str) -> bytes:
        data = self._path(name).read_bytes()
        if not matches_content(data, size=size, digest=digest):
            raise Unverified("Content mismatch")
        return data

    def references(self, tenant: str, identity: ContentId) -> int:
        """Count committed revisions, including restores and quarantined content."""
        with self._transaction() as db:
            scope = _scope(db, tenant, identity)
            return int(
                db.execute(
                    "SELECT count(*) FROM revisions WHERE " + _MATCH, scope
                ).fetchone()[0]
            )

    def _blob(
        self,
        db: sqlite3.Connection,
        tenant: str,
        identity: ContentId,
        *,
        quarantined: bool = False,
    ) -> str:
        row = db.execute(
            "SELECT file,quarantined FROM blobs WHERE " + _MATCH,
            _scope(db, tenant, identity),
        ).fetchone()
        if row is None:
            raise LookupError("Unknown content")
        if row[1] != int(quarantined):
            raise Unverified(
                "Expected quarantined content" if quarantined else "Quarantined content"
            )
        name: str = row[0]
        return name

    def verify(self, tenant: str, identity: ContentId) -> None:
        with self._transaction() as db:
            name = self._blob(db, tenant, identity)
            with self._path(name).open("rb") as stream:
                if ContentId.from_stream(stream) != identity:
                    raise Unverified("Content mismatch")

    def quarantine(self, tenant: str, identity: ContentId) -> None:
        """Block all reads and reuse of this blob without touching its bytes."""
        with self._transaction(write=True) as db:
            if not db.execute(
                "UPDATE blobs SET quarantined=1 WHERE " + _MATCH,
                _scope(db, tenant, identity),
            ).rowcount:
                raise LookupError("Unknown content")

    def repair(self, tenant: str, identity: ContentId, data: bytes) -> None:
        """Replace only a quarantined mapping. Preserve the old file for diagnosis."""
        if ContentId.from_bytes(data) != identity:
            raise Unverified("Replacement mismatch")
        with self._transaction(write=True) as db:
            old = self._blob(db, tenant, identity, quarantined=True)
            scope = _scope(db, tenant, identity)
            db.execute("INSERT INTO retired VALUES(?,?,?,?)", (*scope, old))
            name = self._write(data)
            self._read(name, identity.size, identity.digest)
            db.execute(
                "UPDATE blobs SET file=?, quarantined=0 WHERE " + _MATCH, (name, *scope)
            )

    def _share(self, db: sqlite3.Connection, tenant: str, row: _Revision) -> None:
        identity = ContentId(row.size, row.digest)
        try:
            name = self._blob(db, tenant, identity)
        except LookupError:
            name = self._write(row.data)
            db.execute(
                "INSERT INTO blobs(tenant,size,digest,file) VALUES(?,?,?,?)",
                (tenant, row.size, row.digest, name),
            )
        if self._read(name, row.size, row.digest) != row.data:
            raise Unverified("Different bytes for the same identity")

    def _load(self, db: sqlite3.Connection, tenant: str, key: str) -> Document:
        doc = Document(tenant, key)
        rows: list[_Revision] = []
        shared = _version(db) == 3
        # Only schema 3 maps an identity to one file within this tenant.
        # Recheck the mapping and bytes on each new transaction.
        verified: dict[ContentId, bytes] = {}
        location = "NULL" if shared else "file"
        cursor = db.execute(
            f"""SELECT number,request,source,size,digest,{location} FROM revisions
            WHERE tenant=? AND name=? ORDER BY number""",
            (tenant, key),
        )
        for number, request, source, size, digest, name in cursor:
            try:
                identifiers(request)
            except ValueError as exc:
                raise Unverified("Invalid revision request") from exc
            if number != len(rows) + 1:
                raise Unverified("Invalid revision sequence")
            if shared:
                try:
                    identity = ContentId(size, digest)
                    if identity not in verified:
                        name = self._blob(db, tenant, identity)
                        verified[identity] = self._read(name, size, digest)
                    data = verified[identity]
                except (ValueError, LookupError) as exc:
                    raise Unverified("Invalid blob reference") from exc
            else:
                data = self._read(name, size, digest)
            if source is not None and (
                type(source) is not int
                or not 1 <= source < number
                or rows[source - 1].data != data
            ):
                raise Unverified("Invalid restore source")
            rows.append(_Revision(request, source, size, digest, data))
        object.__setattr__(doc, "_rows", tuple(rows))
        return doc

    def load(self, tenant: str, key: str) -> Document:
        with self._transaction() as db:
            return self._load(db, tenant, key)

    def publish(
        self, tenant: str, key: str, data: bytes, *, request: str, expected: int
    ) -> int:
        return self._append(tenant, key, data, None, request, expected)

    def restore(
        self, tenant: str, key: str, number: int, *, request: str, expected: int
    ) -> int:
        if type(number) is not int:
            raise LookupError("Unknown revision")
        return self._append(tenant, key, b"", number, request, expected)

    def _append(
        self,
        tenant: str,
        key: str,
        data: bytes,
        source: int | None,
        request: str,
        expected: int,
    ) -> int:
        with self._transaction(write=True) as db:
            before = self._load(db, tenant, key)
            if source is None:
                after, number = before.publish(data, request=request, expected=expected)
            else:
                after, number = before.restore(
                    source, request=request, expected=expected
                )
            if after is before:
                return number
            row = after._rows[-1]
            values = (tenant, key, number, request, source, row.size, row.digest)
            if _version(db) == 3:
                self._share(db, tenant, row)
                db.execute("INSERT INTO revisions VALUES(?,?,?,?,?,?,?)", values)
            else:
                name = self._write(row.data)
                db.execute(
                    "INSERT INTO revisions VALUES(?,?,?,?,?,?,?,?)", (*values, name)
                )
            return number
