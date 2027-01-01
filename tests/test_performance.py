"""Structural performance budgets. No wall-clock assertions."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ci.performance import measure, workload
from storeroom.core import Unverified
from storeroom.core.content import ContentId
from storeroom.core.repository import LocalRepository


class Budgets(TestCase):
    def test_inventory(self) -> None:
        self.assertEqual(len(set(workload("unique"))), 8)
        self.assertEqual(workload("repeat"), [bytes(131072)] * 8)
        for mode in ("plain", "revision", "shared"):
            result = measure("tiny", mode)
            self.assertEqual(result["logical"], 1024)
            self.assertEqual(result["files"], 16)
            self.assertEqual("restore_ns" in result, mode != "plain")
            self.assertGreater(result["mib_s"], 0)

    def test_verified_once_per_load(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            repo = LocalRepository.create(root, deduplicate=True)
            for i, data in enumerate((b"a", b"b", b"a")):
                repo.publish("a", "b", data, request=str(i), expected=i)
            repo.restore("a", "b", 2, request="restore", expected=3)
            with patch.object(repo, "_read", wraps=repo._read) as read:
                for count in (2, 4):
                    doc = repo.load("a", "b")
                    self.assertEqual(
                        [doc.read(i) for i in doc.history()], [b"b", b"a", b"b", b"a"]
                    )
                    self.assertEqual(read.call_count, count)
            identity = ContentId(1, sha256(b"a").hexdigest())
            repo.quarantine("a", identity)
            with self.assertRaises(Unverified):
                repo.load("a", "b")
            repo.repair("a", identity, b"a")
            self.assertEqual(repo.load("a", "b").head, 4)
            for path in (root / "files").iterdir():
                if path.read_bytes() == b"b":
                    path.write_bytes(b"c")
            with self.assertRaises(Unverified):
                repo.load("a", "b")

    def test_separate_files(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            repo = LocalRepository.create(root)
            for i in range(2):
                repo.publish("a", "b", b"a", request=str(i), expected=i)
            with patch.object(repo, "_read", wraps=repo._read) as read:
                self.assertEqual(repo.load("a", "b").head, 2)
                self.assertEqual(read.call_count, 2)
