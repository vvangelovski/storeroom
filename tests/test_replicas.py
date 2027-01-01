from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from storeroom.core.content import ContentId
from storeroom.core.replicas import Replicas, placement


class ReplicaTests(TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "vault"
        self.store = Replicas.create(self.root)
        self.item = self.store.put(b"rain=12")
        self.hot = self.root / "hot" / self.item.digest
        self.archive = self.root / "archive" / self.item.digest

    def test_inventory(self) -> None:
        self.assertEqual(self.store.put(b"rain=12"), self.item)
        self.assertEqual(
            [(r.state, r.size) for r in Replicas(self.root).inventory()],
            [("verified", 7), ("missing", 0)],
        )
        with self.assertRaises(ValueError):
            self.store.copy(self.item, "../other")

    def test_copy(self) -> None:
        self.assertEqual(self.store.copy(self.item, "archive"), 7)
        self.assertEqual(self.store.copy(self.item, "archive"), 0)
        empty = self.store.put(b"")
        self.store.copy(empty, "archive")
        self.assertEqual(self.store.read(empty, "archive"), b"")

    def test_recheck_destination(self) -> None:
        with (
            patch.object(
                ContentId, "from_stream", return_value=ContentId.from_bytes(b"bad")
            ),
            self.assertRaises(OSError),
        ):
            self.store.copy(self.item, "archive")
        self.assertFalse(self.archive.exists())
        self.store.copy(self.item, "archive")
        self.assertEqual(self.archive.read_bytes(), b"rain=12")

    def test_resume(self) -> None:
        self.assertEqual(self.store.copy(self.item, "archive", limit=3), 3)
        self.assertEqual(self.store.inventory()[1].state, "partial")
        with self.assertRaises(OSError):
            self.store.preview_gc(())
        self.assertEqual(Replicas(self.root).copy(self.item, "archive"), 4)
        self.assertEqual(self.archive.read_bytes(), self.hot.read_bytes())

    def test_link_interruption(self) -> None:
        with (
            patch.object(Path, "unlink", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.store.copy(self.item, "archive")
        self.assertEqual(self.store.copy(self.item, "archive"), 0)
        self.assertEqual(self.store.inventory()[1].state, "verified")

    def test_damaged_checkpoint(self) -> None:
        self.archive.with_suffix(".part").write_bytes(b"sun")
        with self.assertRaises(OSError):
            self.store.copy(self.item, "archive")
        self.assertFalse(self.archive.exists())

    def test_failover(self) -> None:
        self.store.copy(self.item, "archive")
        self.hot.write_bytes(b"rain=13")
        self.assertEqual(self.store.inventory()[0].state, "corrupt")
        self.assertEqual(self.store.read(self.item), b"rain=12")
        with self.assertRaises(OSError):
            self.store.copy(self.item, "hot")
        self.archive.unlink()
        with self.assertRaises(OSError):
            self.store.read(self.item)

    def test_policy(self) -> None:
        self.assertEqual(placement(29), ("hot",))
        self.assertEqual(placement(30), ("hot", "archive"))
        for bad in (-1, True):
            with self.assertRaises(ValueError):
                placement(3, bad)

    def test_estimate(self) -> None:
        before = self.store.inventory()
        self.assertEqual(
            self.store.estimate(self.item, 31, hot=1, archive=200000000), 2
        )
        self.assertEqual(before, self.store.inventory())
        self.store.copy(self.item, "archive")
        self.assertEqual(self.store.estimate(self.item, 31, hot=1, archive=2), 0)
        with self.assertRaises(ValueError):
            self.store.estimate(self.item, 31, hot=-1, archive=2)

    def test_holds(self) -> None:
        for reason in ("audit", "review", "review"):
            self.store.hold(self.item, reason)
        self.store.release(self.item, "audit")
        with self.assertRaises(KeyError):
            self.store.release(self.item, "audit")
        self.assertEqual(Replicas(self.root).preview_gc(()), [])
        self.store.release(self.item, "review")
        self.assertEqual(len(self.store.preview_gc(())), 1)

    def test_graph(self) -> None:
        a, b = self.store.put(b"a"), self.store.put(b"b")
        self.store.link(a, b)
        self.store.link(b, a)
        self.store.link(b, self.item)
        self.assertEqual(self.store.reachable((self.item,)), {self.item})
        self.store.hold(a, "review")
        self.assertEqual(self.store.reachable(()), {a, b, self.item})
        with self.assertRaises(KeyError):
            self.store.preview_gc((ContentId.from_bytes(b"unknown"),))

    def test_preview(self) -> None:
        self.store.copy(self.item, "archive")
        keep = self.store.put(b"keep")
        before = self.store.inventory()
        self.assertEqual(
            self.store.preview_gc((keep,)),
            [r for r in before if r.identity == self.item],
        )
        self.assertEqual(self.store.inventory(), before)
        (self.root / "hot" / "unknown").write_bytes(b"?")
        with self.assertRaises(OSError):
            self.store.preview_gc(())

    def test_restore(self) -> None:
        self.store.copy(self.item, "archive")
        self.hot.rename(self.root / "saved")
        reopened = Replicas(self.root)
        self.assertEqual(reopened.copy(self.item, "hot"), 7)
        self.assertEqual(self.hot.read_bytes(), (self.root / "saved").read_bytes())
