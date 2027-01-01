"""Append-only local collections of small immutable artifacts."""

import json
import re
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Self
from uuid import uuid4

from . import Unverified
from .content import ContentId
from .repository import SchemaError, _check_database

MAX_ITEMS = 512
MAX_BYTES = 4 * 1024 * 1024


def _label(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(
        "[a-z0-9][a-z0-9_-]{0,63}", value
    ):
        raise ValueError("Expected lowercase ASCII label")
    return value


@dataclass(frozen=True, slots=True)
class Partition:
    source: str
    period: str

    def __post_init__(self) -> None:
        _label(self.source)
        _label(self.period)


@dataclass(frozen=True, slots=True)
class Checkpoint:
    collection: str
    number: int
    digest: str

    def __post_init__(self) -> None:
        if not re.fullmatch("[a-f0-9]{32}", self.collection):
            raise ValueError("Invalid collection")
        ContentId(self.number, self.digest)


def _digest(
    previous: str, part: Partition, rows: list[tuple[str, int, int, str]]
) -> str:
    manifest = json.dumps(
        [previous, part.source, part.period, rows], separators=(",", ":")
    )
    return sha256(manifest.encode()).hexdigest()


def _check(db: sqlite3.Connection, point: Checkpoint) -> None:
    if db.execute("SELECT id FROM collection").fetchall() != [
        (point.collection,)
    ] or db.execute(
        "SELECT digest FROM packs WHERE n=?", (point.number,)
    ).fetchone() != (point.digest,):
        raise Unverified("Missing or divergent checkpoint")


@dataclass(frozen=True, slots=True)
class Collection:
    path: Path

    @classmethod
    def create(cls, path: Path) -> Self:
        path.touch(exist_ok=False)
        identity = uuid4().hex
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
            BEGIN IMMEDIATE;
            PRAGMA application_id=1396920140;
            PRAGMA user_version=1;
            CREATE TABLE collection(id TEXT PRIMARY KEY NOT NULL);
            CREATE TABLE packs(n INTEGER PRIMARY KEY, source TEXT NOT NULL,
                period TEXT NOT NULL, digest TEXT NOT NULL, data BLOB NOT NULL);
            CREATE INDEX partitions ON packs(source,period,n);
            CREATE TABLE entries(id TEXT PRIMARY KEY NOT NULL, pack INTEGER NOT NULL,
                pos INTEGER NOT NULL, start INTEGER NOT NULL, size INTEGER NOT NULL,
                digest TEXT NOT NULL, UNIQUE(pack,pos));
            """)
            db.execute("INSERT INTO collection VALUES(?)", (identity,))
            db.execute(
                "INSERT INTO packs VALUES(0,'','',?,X'')",
                (sha256(identity.encode()).hexdigest(),),
            )
        return cls(path.resolve())

    @contextmanager
    def _open(self, write: bool = False) -> Iterator[sqlite3.Connection]:
        _check_database(self.path)
        mode = "rw" if write else "ro"
        with (
            closing(
                sqlite3.connect(
                    self.path.resolve().as_uri() + "?mode=" + mode, uri=True
                )
            ) as db,
            db,
        ):
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if db.execute("PRAGMA application_id").fetchone() != (
                1396920140,
            ) or db.execute("PRAGMA user_version").fetchone() != (1,):
                raise SchemaError("Unknown collection schema")
            yield db

    def snapshot(self, point: Checkpoint | None = None) -> "Snapshot":
        with self._open() as db:
            if point is None:
                row = db.execute(
                    "SELECT id,n,digest FROM collection,packs ORDER BY n DESC LIMIT 1"
                ).fetchone()
                if not row:
                    raise Unverified("Missing collection head")
                point = Checkpoint(*row)
            _check(db, point)
            return Snapshot(self, point)

    def append(
        self, part: Partition, items: Iterable[tuple[str, bytes]], *, after: Checkpoint
    ) -> Checkpoint:
        """Commit one bounded batch or acknowledge its exact replay."""
        data = bytearray()
        rows: list[tuple[str, int, int, str]] = []
        for key, value in items:
            if (
                type(value) is not bytes
                or len(rows) >= MAX_ITEMS
                or len(data) + len(value) > MAX_BYTES
            ):
                raise ValueError("Expected bounded batch of bytes")
            content = ContentId.from_bytes(value)
            rows.append((_label(key), len(data), content.size, content.digest))
            data.extend(value)
        if not rows or not isinstance(part, Partition):
            raise ValueError("Expected one nonempty partition batch")
        n = after.number + 1
        digest = _digest(after.digest, part, rows)
        point = Checkpoint(after.collection, n, digest)
        with self._open(True) as db:
            _check(db, after)
            head = db.execute("SELECT max(n) FROM packs").fetchone()[0]
            if head != after.number:
                if db.execute(
                    "SELECT digest FROM packs WHERE n=?", (n,)
                ).fetchone() != (digest,):
                    raise ValueError("Conflicting batch")
                return point
            db.execute(
                "INSERT INTO packs VALUES(?,?,?,?,?)",
                (n, part.source, part.period, digest, data),
            )
            try:
                db.executemany(
                    "INSERT INTO entries VALUES(?,?,?,?,?,?)",
                    (
                        (key, n, i, start, size, h)
                        for i, (key, start, size, h) in enumerate(rows)
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("Duplicate logical ID") from exc
        return point


@dataclass(frozen=True, slots=True)
class Snapshot:
    store: Collection
    point: Checkpoint

    def ids(self, part: Partition) -> Iterator[str]:
        with self.store._open() as db:
            _check(db, self.point)
            for (key,) in db.execute(
                """SELECT id FROM packs JOIN entries ON n=pack
                WHERE source=? AND period=? AND n<=? ORDER BY n,pos""",
                (part.source, part.period, self.point.number),
            ):
                yield key

    def read(self, key: str, start: int = 0, stop: int | None = None) -> bytes:
        with self.store._open() as db:
            _check(db, self.point)
            row = db.execute(
                "SELECT pack,start,size,digest FROM entries WHERE id=? AND pack<=?",
                (_label(key), self.point.number),
            ).fetchone()
            if row is None:
                raise KeyError(key)
            pack, offset, size, digest = row
            if stop is None:
                stop = size
            if (
                type(start) is not int
                or type(stop) is not int
                or not 0 <= start <= stop <= size
            ):
                raise ValueError("Invalid byte range")
            with db.blobopen("packs", "data", pack, readonly=True) as blob:
                if pack <= 0 or offset < 0 or offset + size > len(blob):
                    raise Unverified("Damaged index")
                blob.seek(offset + start)
                data = blob.read(stop - start)
            if (
                start == 0
                and stop == size
                and ContentId.from_bytes(data) != ContentId(size, digest)
            ):
                raise Unverified("Damaged artifact")
            return data

    def scan(self) -> int:
        """Recompute the chain and all artifact digests with bounded reads."""
        with self.store._open() as db:
            _check(db, self.point)
            previous = sha256(self.point.collection.encode()).hexdigest()
            count = 0
            for number in range(1, self.point.number + 1):
                pack = db.execute(
                    "SELECT source,period,digest FROM packs WHERE n=?", (number,)
                ).fetchone()
                if not pack:
                    raise Unverified("Missing pack")
                source, period, digest = pack
                rows: list[tuple[str, int, int, str]] = []
                with db.blobopen("packs", "data", number, readonly=True) as blob:
                    if len(blob) > MAX_BYTES:
                        raise Unverified("Oversized pack")
                    for pos, key, start, size, h in db.execute(
                        "SELECT pos,id,start,size,digest FROM entries WHERE pack=? ORDER BY pos",
                        (number,),
                    ):
                        if (
                            pos != len(rows)
                            or pos >= MAX_ITEMS
                            or start != blob.tell()
                            or size < 0
                            or start + size > len(blob)
                        ):
                            raise Unverified("Damaged index")
                        content = sha256()
                        left = size
                        while left:
                            chunk = blob.read(min(left, 65536))
                            if not chunk:
                                raise Unverified("Short read")
                            content.update(chunk)
                            left -= len(chunk)
                        if content.hexdigest() != h:
                            raise Unverified("Damaged artifact")
                        rows.append((_label(key), start, size, h))
                    if not rows or blob.tell() != len(blob):
                        raise Unverified("Incomplete pack")
                previous = _digest(previous, Partition(source, period), rows)
                if previous != digest:
                    raise Unverified("Damaged manifest")
                count += len(rows)
            if previous != self.point.digest or db.execute(
                "SELECT count(*) FROM entries WHERE pack<=?", (self.point.number,)
            ).fetchone() != (count,):
                raise Unverified("Inconsistent snapshot")
            return count
