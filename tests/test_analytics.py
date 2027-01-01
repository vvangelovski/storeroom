import subprocess
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from storeroom import analytics as a
from storeroom.core import Unverified
from storeroom.core.collections import Collection, Partition
from storeroom.core.content import ContentId


class Plain(unittest.TestCase):
    def test_isolated(self) -> None:
        subprocess.run(
            [
                sys.executable,
                "-ES",
                "-c",
                """
import sys
from storeroom.analytics import export
assert '_duckdb' not in sys.modules and 'django' not in sys.modules
try:
    export(None)
except ImportError as exc:
    assert '[analytics]' in str(exc)
else:
    raise AssertionError
""",
            ],
            check=True,
            timeout=10,
        )

    def test_types(self) -> None:
        for size in (True, -1, 2**30):
            with self.assertRaises(ValueError):
                a.Entry("rain", "apr", "a", 1, 0, size, "0" * 64, 0)


@unittest.skipUnless(find_spec("_duckdb"), "requires analytics extra")
class Analytics(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Collection.create(Path(temp.name) / "data")
        self.empty = self.store.snapshot()
        self.part = Partition("north", "apr")
        point = self.store.append(
            self.part, [("a", b""), ("b", b"123")], after=self.empty.point
        )
        point = self.store.append(
            Partition("south", "apr"), [("c", b"abcd")], after=point
        )
        self.view = self.store.snapshot(point)
        self.file = a.export(self.view)

    def test_parquet(self) -> None:
        data, receipt = self.file
        self.assertEqual(data[:4], b"PAR1")
        self.assertEqual(ContentId.from_bytes(data), receipt)
        self.assertEqual(list(a.scan(*self.file)), list(a.manifest(self.view)))

    def legacy(self, version: int) -> tuple[bytes, ContentId]:
        with a._engine() as (db, path):
            db.execute(
                f"""COPY (SELECT {version} AS version,'north' AS source,'apr' AS period,
                'a' AS item,1::BIGINT AS pack,0 AS position,0::BIGINT AS size,
                '{ContentId.from_bytes(b"").digest}' AS digest) TO ? (FORMAT PARQUET)""",
                [str(path)],
            )
            data = path.read_bytes()
            return data, ContentId.from_bytes(data)

    def test_evolution(self) -> None:
        self.assertIsNone(next(a.scan(*self.legacy(1))).byte_start)
        for version in (2, 3):
            with self.assertRaises(ValueError):
                list(a.scan(*self.legacy(version)))

    def test_boundary(self) -> None:
        data, receipt = self.file
        with patch.object(a, "_engine", side_effect=AssertionError):
            with self.assertRaises(Unverified):
                list(a.scan(data[:-1], receipt))
            with self.assertRaises(ValueError):
                list(a.scan(*self.file, partition="x' OR true --"))  # type: ignore[arg-type]
        import _duckdb

        with a._engine() as (db, path):
            self.assertEqual(
                db.execute(
                    "SELECT current_setting('threads'),current_setting('enable_external_access')"
                ).fetchone(),
                (1, False),
            )
            with self.assertRaises(_duckdb.PermissionException):
                db.execute(
                    "SELECT * FROM read_parquet(?)",
                    [str(path.parent / "other.parquet")],
                )
        self.assertFalse(path.parent.exists())

    def test_filter(self) -> None:
        self.assertEqual(
            [x.item for x in a.scan(*self.file, partition=self.part, minimum=3)], ["b"]
        )
        self.assertEqual(list(a.scan(*self.file, minimum=5)), [])
        with self.assertRaises(ValueError):
            list(a.scan(*self.file, minimum=True))

    def test_stats(self) -> None:
        self.assertEqual(
            list(a.statistics(*self.file)),
            [
                a.Statistics(self.part, 2, 3, 0, 3),
                a.Statistics(Partition("south", "apr"), 1, 4, 4, 4),
            ],
        )

    def test_roundtrip(self) -> None:
        point = self.store.append(self.part, [("d", b"new")], after=self.view.point)
        self.assertEqual(a.verify(self.view, *self.file), 3)
        self.assertEqual(a.verify(self.empty, *a.export(self.empty)), 0)
        with self.assertRaises(ValueError):
            a.verify(self.store.snapshot(point), *self.file)
        with self.assertRaises(Unverified):
            a.verify(self.view, *self.changed())

    def changed(self) -> tuple[bytes, ContentId]:
        other = Collection.create(self.store.path.parent / "other")
        point = other.append(
            self.part, [("x", b"changed")], after=other.snapshot().point
        )
        return a.export(other.snapshot(point))

    def test_bounds(self) -> None:
        with patch.object(a, "MAX_ROWS", 2):
            with self.assertRaises(ValueError):
                a.export(self.view)
            with self.assertRaises(ValueError):
                list(a.scan(*self.file))
        with patch.object(a, "MAX_FILE", 10):
            with self.assertRaises(ValueError):
                a.export(self.view)
            with self.assertRaises(Unverified):
                list(a.scan(*self.file))

    def test_batches(self) -> None:
        point = self.store.append(
            self.part, ((f"x{i}", b"x") for i in range(256)), after=self.view.point
        )
        view = self.store.snapshot(point)
        self.assertEqual(a.verify(view, *a.export(view)), 259)
