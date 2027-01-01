"""Single-owner local replicas for small immutable artifacts."""

import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Self

from ._validation import identifiers
from .content import ContentId

TIERS = ("hot", "archive")


@dataclass(frozen=True)
class Replica:
    identity: ContentId
    tier: str
    state: str
    size: int


def placement(age_days: int, archive_after: int = 30) -> tuple[str, ...]:
    """Keep the primary and add an archive copy when due."""
    if any(type(n) is not int or n < 0 for n in (age_days, archive_after)):
        raise ValueError("Expected whole nonnegative days")
    return TIERS if age_days >= archive_after else TIERS[:1]


class Replicas:
    @classmethod
    def create(cls, root: Path) -> Self:
        root.mkdir(mode=0o700)
        for tier in TIERS:
            (root / tier).mkdir()
        with closing(sqlite3.connect(root / "catalog.db")) as db:
            db.executescript("""
            CREATE TABLE objects(digest TEXT PRIMARY KEY, size INTEGER NOT NULL);
            CREATE TABLE pins(digest TEXT REFERENCES objects, reason TEXT,
                              PRIMARY KEY(digest,reason));
            CREATE TABLE edges(parent TEXT REFERENCES objects, child TEXT REFERENCES objects,
                               PRIMARY KEY(parent,child));
            """)
        return cls(root)

    def __init__(self, root: Path):
        self.root = root.absolute()
        with self._db() as db:
            db.execute("SELECT digest,size FROM objects LIMIT 0")

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        path = self.root / "catalog.db"
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            yield db

    @staticmethod
    def _known(db: sqlite3.Connection, item: ContentId) -> None:
        if not db.execute(
            "SELECT 1 FROM objects WHERE digest=? AND size=?", (item.digest, item.size)
        ).fetchone():
            raise KeyError(item)

    def _path(self, item: ContentId, tier: str) -> Path:
        if tier not in TIERS:
            raise ValueError("Unknown tier")
        directory = self.root / tier
        if directory.is_symlink() or not directory.is_dir():
            raise OSError("Unsafe or unavailable tier")
        return directory / item.digest

    @staticmethod
    def _regular(path: Path) -> bool:
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise OSError("Unsafe replica path")
        return path.is_file()

    def _inspect(self, item: ContentId, tier: str) -> Replica:
        path = self._path(item, tier)
        partial = path.with_suffix(".part")
        if self._regular(path):
            with path.open("rb") as stream:
                actual = ContentId.from_stream(stream)
            state = "verified" if actual == item else "corrupt"
            if self._regular(partial):
                state = "ambiguous"
            return Replica(item, tier, state, actual.size)
        if self._regular(partial):
            return Replica(item, tier, "partial", partial.stat().st_size)
        return Replica(item, tier, "missing", 0)

    def inventory(self) -> list[Replica]:
        with self._db() as db:
            return [
                self._inspect(ContentId(size, digest), tier)
                for digest, size in db.execute(
                    "SELECT digest,size FROM objects ORDER BY digest"
                )
                for tier in TIERS
            ]

    def _write(self, item: ContentId, data: bytes, tier: str, limit: int | None) -> int:
        if limit is not None and (type(limit) is not int or limit <= 0):
            raise ValueError("Expected a positive byte budget")
        row = self._inspect(item, tier)
        if row.state == "verified":
            return 0
        if row.state == "ambiguous":
            path = self._path(item, tier)
            partial = path.with_suffix(".part")
            if (
                path.samefile(partial)
                and path.stat().st_size == item.size
                and path.read_bytes() == data
            ):
                partial.unlink()
                return 0
        if row.state not in ("missing", "partial"):
            raise OSError("Refusing to overwrite replica")
        path = self._path(item, tier)
        partial = path.with_suffix(".part")
        start = row.size
        if row.state == "partial" and (
            start > item.size or partial.read_bytes() != data[:start]
        ):
            raise OSError("Invalid checkpoint")
        chunk = data[start:] if limit is None else data[start : start + limit]
        with partial.open("ab" if row.state == "partial" else "xb") as out:
            if out.write(chunk) != len(chunk):
                raise OSError("Short write")
            out.flush()
            os.fsync(out.fileno())
        if start + len(chunk) == item.size:
            with partial.open("rb") as stream:
                if ContentId.from_stream(stream) != item:
                    raise OSError("Copy verification failed")
            os.link(partial, path)
            partial.unlink()
        return len(chunk)

    def put(self, data: bytes) -> ContentId:
        item = ContentId.from_bytes(data)
        with self._db() as db:
            db.execute(
                "INSERT OR IGNORE INTO objects VALUES (?,?)", (item.digest, item.size)
            )
            self._known(db, item)
        self._write(item, data, "hot", None)
        return item

    def read(self, item: ContentId, preferred: str = "hot") -> bytes:
        with self._db() as db:
            self._known(db, item)
        if preferred not in TIERS:
            raise ValueError("Unknown tier")
        for tier in sorted(TIERS, key=lambda t: t != preferred):
            try:
                path = self._path(item, tier)
                if self._regular(path):
                    with path.open("rb") as stream:
                        data = stream.read(item.size + 1)
                    if ContentId.from_bytes(data) == item:
                        return data
            except OSError:
                continue
        raise OSError("No verified replica")

    def copy(self, item: ContentId, tier: str, *, limit: int | None = None) -> int:
        return self._write(item, self.read(item), tier, limit)

    def estimate(
        self,
        item: ContentId,
        age_days: int,
        *,
        hot: int,
        archive: int,
        archive_after: int = 30,
    ) -> int:
        """Additional monthly cost in caller units per decimal GB, rounded up."""
        if any(type(n) is not int or n < 0 for n in (hot, archive)):
            raise ValueError("Invalid rate")
        with self._db() as db:
            self._known(db, item)
        total = 0
        for tier in placement(age_days, archive_after):
            row = self._inspect(item, tier)
            if row.state == "missing":
                total += item.size * (hot if tier == "hot" else archive)
            elif row.state != "verified":
                raise OSError("Resolve damaged or incomplete copy first")
        return (total + 999999999) // 1000000000

    def hold(self, item: ContentId, reason: str) -> None:
        identifiers(reason)
        with self._db() as db:
            self._known(db, item)
            db.execute("INSERT OR IGNORE INTO pins VALUES (?,?)", (item.digest, reason))

    def release(self, item: ContentId, reason: str) -> None:
        identifiers(reason)
        with self._db() as db:
            self._known(db, item)
            if not db.execute(
                "DELETE FROM pins WHERE digest=? AND reason=?", (item.digest, reason)
            ).rowcount:
                raise KeyError(reason)

    def link(self, parent: ContentId, child: ContentId) -> None:
        with self._db() as db:
            for item in (parent, child):
                self._known(db, item)
            db.execute(
                "INSERT OR IGNORE INTO edges VALUES (?,?)",
                (parent.digest, child.digest),
            )

    def reachable(self, roots: tuple[ContentId, ...]) -> set[ContentId]:
        with self._db() as db:
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise OSError("Broken catalog references")
            db.execute("CREATE TEMP TABLE roots(digest TEXT PRIMARY KEY)")
            for item in roots:
                self._known(db, item)
                db.execute("INSERT OR IGNORE INTO roots VALUES (?)", (item.digest,))
            rows = db.execute("""
                WITH RECURSIVE live(digest) AS (
                    SELECT digest FROM roots UNION SELECT digest FROM pins
                    UNION SELECT child FROM edges JOIN live ON parent=live.digest
                ) SELECT digest,size FROM objects JOIN live USING(digest)
            """)
            return {ContentId(size, digest) for digest, size in rows}

    def preview_gc(self, roots: tuple[ContentId, ...]) -> list[Replica]:
        live = self.reachable(roots)
        rows = self.inventory()
        expected = {
            self._path(r.identity, r.tier) for r in rows if r.state == "verified"
        }
        for tier in TIERS:
            directory = self.root / tier
            if directory.is_symlink() or any(
                p not in expected for p in directory.iterdir()
            ):
                raise OSError("Unaccounted replica files")
        if any(r.state not in ("missing", "verified") for r in rows) or live - {
            r.identity for r in rows if r.state == "verified"
        }:
            raise OSError("Resolve incomplete inventory before review")
        return [r for r in rows if r.identity not in live and r.state == "verified"]
