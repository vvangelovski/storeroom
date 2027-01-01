import json
import sqlite3
from contextlib import closing
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from storeroom.core import Unverified
from storeroom.core.collections import (
    MAX_BYTES,
    MAX_ITEMS,
    Checkpoint,
    Collection,
    Partition,
)
from storeroom.core.repository import SchemaError

NORTH = Partition("north", "2026-04")
SOUTH = Partition("south", "2026-04")
BATCH = [("n01", b"rain"), ("n02", b"snow")]


class CollectionTests(TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "weather.db"
        self.store = Collection.create(self.path)
        self.zero = self.store.snapshot().point

    def change(self, sql: str) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(sql)

    def test_partition_schema(self) -> None:
        for bad in ["", "a/b", "North", "a" * 65, "é"]:
            with self.assertRaises(ValueError):
                Partition(bad, "2026")
        with self.assertRaises(FileExistsError):
            Collection.create(self.path)
        self.change("PRAGMA user_version=9")
        with self.assertRaises(SchemaError):
            self.store.snapshot()

    def test_logical_identity(self) -> None:
        point = self.store.append(NORTH, BATCH, after=self.zero)
        other = Collection.create(self.path.with_name("other"))
        other.append(SOUTH, reversed(BATCH), after=other.snapshot().point)
        self.assertEqual(other.snapshot().read("n01"), b"rain")
        with self.assertRaises(ValueError):
            self.store.append(SOUTH, [("n01", b"sun")], after=point)
        with self.assertRaises(ValueError):
            self.store.append(SOUTH, [("../", b"x")], after=point)

    def test_packing(self) -> None:
        point = self.store.append(NORTH, BATCH, after=self.zero)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(
                db.execute("SELECT data FROM packs WHERE n>0").fetchall(),
                [(b"rainsnow",)],
            )
        self.store.append(NORTH, [("empty", b"")], after=point)
        self.assertEqual(self.store.snapshot().read("empty"), b"")
        self.assertEqual(self.store.snapshot().scan(), 3)

    def test_atomic_increment(self) -> None:
        first = self.store.append(NORTH, BATCH, after=self.zero)
        with self.assertRaises(ValueError):
            self.store.append(SOUTH, [("s01", b""), *BATCH], after=first)
        self.assertEqual(self.store.snapshot().point, first)
        self.store.append(SOUTH, [("s01", b"")], after=first)
        snap = self.store.snapshot()
        self.assertEqual(list(snap.ids(SOUTH)), ["s01"])
        self.assertEqual(list(snap.ids(NORTH)), ["n01", "n02"])

    def test_resume(self) -> None:
        first = self.store.append(NORTH, BATCH, after=self.zero)
        fresh = Collection(self.path)
        saved = Checkpoint(**json.loads(json.dumps(asdict(self.zero))))
        self.assertEqual(fresh.append(NORTH, BATCH, after=saved), first)
        with self.assertRaises(ValueError):
            fresh.append(NORTH, reversed(BATCH), after=saved)
        with self.assertRaises(Unverified):
            fresh.snapshot(replace(first, collection="0" * 32))

    def test_snapshot(self) -> None:
        first = self.store.append(NORTH, BATCH, after=self.zero)
        old = self.store.snapshot()
        self.store.append(NORTH, [("n03", b"sun")], after=first)
        self.assertEqual(old.scan(), 2)
        self.assertEqual(list(old.ids(NORTH)), ["n01", "n02"])
        with self.assertRaises(KeyError):
            old.read("n03")
        self.assertEqual(Collection(self.path).snapshot(first).scan(), 2)
        self.assertEqual(self.store.snapshot().scan(), 3)

    def test_range(self) -> None:
        self.store.append(NORTH, BATCH, after=self.zero)
        snapshot = self.store.snapshot()
        self.assertEqual(snapshot.read("n02", 1, 3), b"no")
        self.assertEqual(snapshot.read("n02", 4), b"")
        for a, b in [(-1, 0), (2, 1), (0, 5), (False, 1)]:
            with self.assertRaises(ValueError):
                snapshot.read("n01", a, b)

    def test_stream(self) -> None:
        self.store.append(NORTH, [("log", b"x" * 140000)], after=self.zero)
        snap = self.store.snapshot()
        self.assertEqual(snap.scan(), 1)
        self.change("UPDATE packs SET data=zeroblob(140000) WHERE n=1")
        with self.assertRaises(Unverified):
            snap.scan()
        with self.assertRaises(Unverified):
            snap.read("log")

    def test_manifest(self) -> None:
        self.store.append(NORTH, BATCH, after=self.zero)
        snap = self.store.snapshot()
        self.change("UPDATE entries SET id='other' WHERE id='n01'")
        with self.assertRaises(Unverified):
            snap.scan()
        self.change("DELETE FROM entries WHERE id='other'")
        with self.assertRaises(Unverified):
            snap.scan()

    def test_bounds(self) -> None:
        for items in [
            [],
            [("a", b"0" * (MAX_BYTES + 1))],
            [("b", b"")] * (MAX_ITEMS + 1),
        ]:
            with self.assertRaises(ValueError):
                self.store.append(NORTH, items, after=self.zero)
        self.assertEqual(self.store.snapshot().scan(), 0)

    def test_synthetic(self) -> None:
        point = self.zero
        for i in range(8):
            point = self.store.append(
                NORTH, ((f"{i}-{j}", bytes([i]) * 64) for j in range(128)), after=point
            )
        snap = self.store.snapshot()
        self.assertEqual(snap.scan(), 1024)
        self.assertEqual(snap.read("7-127", 60), b"\x07" * 4)
