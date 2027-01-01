"""Small, receipt-checked Parquet indexes for local collection snapshots."""

from collections.abc import Generator, Iterator
from contextlib import closing, contextmanager
from dataclasses import astuple, dataclass
from itertools import batched
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from .core import Unverified
from .core.collections import MAX_BYTES, MAX_ITEMS, Partition, Snapshot, _label
from .core.content import ContentId

MAX_ROWS = 16384
MAX_FILE = 8 * 1024 * 1024
_COLUMNS = (
    "version",
    "source",
    "period",
    "item",
    "pack",
    "position",
    "size",
    "digest",
    "byte_start",
)
_TYPES = (
    "INTEGER",
    "VARCHAR",
    "VARCHAR",
    "VARCHAR",
    "BIGINT",
    "INTEGER",
    "BIGINT",
    "VARCHAR",
    "BIGINT",
)


@dataclass(frozen=True, slots=True)
class Entry:
    source: str
    period: str
    item: str
    pack: int
    position: int
    size: int
    digest: str
    byte_start: int | None

    def __post_init__(self) -> None:
        Partition(self.source, self.period)
        _label(self.item)
        ContentId(self.size, self.digest)
        if (
            type(self.pack) is not int
            or self.pack < 1
            or type(self.position) is not int
            or not 0 <= self.position < MAX_ITEMS
            or self.size > MAX_BYTES
            or (
                self.byte_start is not None
                and (
                    type(self.byte_start) is not int
                    or not 0 <= self.byte_start <= MAX_BYTES - self.size
                )
            )
        ):
            raise ValueError("Invalid manifest coordinates")


def manifest(view: Snapshot) -> Generator[Entry, None, None]:
    """Validate the pinned collection before projecting its index."""
    if view.scan() > MAX_ROWS:
        raise ValueError("Too many entries")
    with view.store._open() as db:
        for row in db.execute(
            """SELECT source,period,id,pack,pos,size,entries.digest,start
            FROM entries JOIN packs ON pack=n WHERE pack<=? ORDER BY pack,pos""",
            (view.point.number,),
        ):
            yield Entry(*row)


@contextmanager
def _engine() -> Iterator[tuple[Any, Path]]:
    try:
        # Avoid starting the Python wrapper's global default connection.
        import _duckdb
    except ImportError as exc:
        raise ImportError("Install django-storeroom[analytics]") from exc
    with (
        TemporaryDirectory(dir="/tmp") as directory,
        closing(
            _duckdb.connect(
                config={
                    "threads": 1,
                    "memory_limit": "64MB",
                    "temp_directory": "",
                    "autoload_known_extensions": False,
                    "autoinstall_known_extensions": False,
                }
            )
        ) as db,
    ):
        path = Path(directory) / "index.parquet"
        db.execute("SET allowed_paths = ?", [[str(path)]])
        db.execute("SET enable_external_access = false")
        yield db, path


def export(view: Snapshot) -> tuple[bytes, ContentId]:
    """Return a version-two index and its independent byte receipt."""
    with _engine() as (db, path):
        columns = ", ".join(
            f"{name} {kind} NOT NULL"
            for name, kind in zip(_COLUMNS, _TYPES, strict=True)
        )
        db.execute(f"CREATE TABLE records ({columns})")
        for group in batched(manifest(view), 128):
            db.executemany(
                "INSERT INTO records VALUES (?,?,?,?,?,?,?,?,?)",
                [(2, *astuple(entry)) for entry in group],
            )
        db.execute("COPY records TO ? (FORMAT PARQUET)", [str(path)])
        with path.open("rb") as stream:
            data = stream.read(MAX_FILE + 1)
        if len(data) > MAX_FILE:
            raise ValueError("Oversized export")
        return data, ContentId.from_bytes(data)


@contextmanager
def _open(data: bytes, receipt: ContentId) -> Iterator[Any]:
    if (
        len(data) > MAX_FILE
        or type(receipt) is not ContentId
        or ContentId.from_bytes(data) != receipt
    ):
        raise Unverified("Unexpected Parquet bytes")
    with _engine() as (db, path):
        path.write_bytes(data)
        db.execute(
            f"CREATE VIEW dataset AS SELECT * FROM read_parquet('{path}', hive_partitioning=false)"
        )
        schema = [(r[0], r[1]) for r in db.execute("DESCRIBE dataset").fetchall()]
        current = list(zip(_COLUMNS, _TYPES, strict=True))
        if schema == current:
            version = 2
        elif schema == current[:-1]:
            version = 1
        else:
            raise ValueError("Unknown Parquet schema")
        if db.execute("SELECT count(*) FROM dataset").fetchone()[0] > MAX_ROWS:
            raise ValueError("Too many entries")
        projection = "*" if version == 2 else "*, NULL::BIGINT AS byte_start"
        db.execute(f"CREATE VIEW normalized AS SELECT {projection} FROM dataset")
        db.execute("SELECT * FROM normalized ORDER BY pack,position")
        seen = set()
        previous = (0, -1)
        end = 0
        while row := db.fetchone():
            if row[0] != version or (version == 2 and row[-1] is None):
                raise ValueError("Invalid manifest version or offset")
            entry = Entry(*row[1:])
            if entry.pack != previous[0]:
                if entry.pack != previous[0] + 1:
                    raise ValueError("Missing pack")
                previous = (entry.pack, -1)
                part = (entry.source, entry.period)
                end = 0
            if (
                entry.item in seen
                or entry.position != previous[1] + 1
                or part != (entry.source, entry.period)
                or entry.byte_start not in (None, end)
                or end + entry.size > MAX_BYTES
            ):
                raise ValueError("Inconsistent manifest")
            seen.add(entry.item)
            previous = entry.pack, entry.position
            end += entry.size
        yield db


def scan(
    data: bytes,
    receipt: ContentId,
    *,
    partition: Partition | None = None,
    minimum: int = 0,
) -> Generator[Entry, None, None]:
    """Yield matching entries in collection order."""
    if type(minimum) is not int or minimum < 0 or minimum > MAX_BYTES:
        raise ValueError("Invalid minimum size")
    args: list[object] = [minimum]
    where = "size>=?"
    if partition is not None:
        if type(partition) is not Partition:
            raise ValueError("Expected partition")
        where += " AND source=? AND period=?"
        args.extend([partition.source, partition.period])
    with _open(data, receipt) as db:
        db.execute(
            f"SELECT * FROM normalized WHERE {where} ORDER BY pack,position", args
        )
        while row := db.fetchone():
            yield Entry(*row[1:])


@dataclass(frozen=True, slots=True)
class Statistics:
    partition: Partition
    count: int
    total: int
    smallest: int
    largest: int


def statistics(data: bytes, receipt: ContentId) -> Generator[Statistics, None, None]:
    with _open(data, receipt) as db:
        db.execute("""SELECT source,period,count(*),sum(size),min(size),max(size)
            FROM normalized GROUP BY source,period ORDER BY source,period""")
        while row := db.fetchone():
            yield Statistics(Partition(*row[:2]), *row[2:])


def verify(view: Snapshot, data: bytes, receipt: ContentId) -> int:
    """Compare every available field with the verified collection."""
    count = 0
    with closing(scan(data, receipt)) as rows, closing(manifest(view)) as expected:
        for actual, original in zip(rows, expected, strict=True):
            if actual != original and not (
                actual.byte_start is None
                and astuple(actual)[:-1] == astuple(original)[:-1]
            ):
                raise Unverified("Manifest differs from snapshot")
            count += 1
    return count
