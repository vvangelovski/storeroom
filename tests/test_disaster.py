"""Destructive drills confined to fresh private directories."""

import sqlite3
import subprocess
import sys
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from unittest import TestCase

from storeroom.core import Unverified
from storeroom.core.replicas import Replicas
from storeroom.core.repository import LocalRepository

# Run in a separate interpreter so no context manager can clean up on exit.
_WRITER = """
import os, sys
from contextlib import contextmanager
sys.path.insert(0, sys.argv[1])
from storeroom.core.repository import LocalRepository

class Writer(LocalRepository):
    def _write_bytes(self, stream, data):
        if cut == 'stage':
            stream.write(data[:2])
            stream.flush()
            os._exit(71)
        return super()._write_bytes(stream, data)

    @contextmanager
    def _transaction(self, *, write=False):
        with super()._transaction(write=write) as db:
            yield db
            if write and cut == 'insert':
                if db.execute('SELECT count(*) FROM revisions').fetchone() == (2,):
                    os._exit(72)
        if write and cut == 'reply':
            os._exit(73)

cut = sys.argv[3]
Writer(sys.argv[2]).publish('a','log',b'next',expected=1,request='two')
"""


class Recovery(TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)

    def check_history(self, root: Path, expected: list[bytes]) -> None:
        # External receipt model. Even a consistent but stale index must fail.
        doc = LocalRepository(root).load("a", "log")
        self.assertEqual(doc.head, len(expected))
        self.assertEqual([doc.read(i) for i in range(1, doc.head + 1)], expected)
        with closing(sqlite3.connect(root / "index.sqlite3")) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(
                db.execute(
                    "SELECT request,size,digest FROM revisions ORDER BY number"
                ).fetchall(),
                [
                    (key, len(data), sha256(data).hexdigest())
                    for key, data in zip(
                        ("one", "two", "three"), expected, strict=False
                    )
                ],
            )

    def interrupt(self, cut: str, code: int) -> None:
        for version in (1, 2, 3):
            with self.subTest(version=version):
                root = self.base / str(version)
                repo = LocalRepository.create(root, deduplicate=version == 3)
                if version == 1:
                    repo.migrate(1)
                repo.publish("a", "log", b"old", expected=0, request="one")
                result = subprocess.run(
                    [
                        sys.executable,
                        "-ISB",
                        "-c",
                        _WRITER,
                        str(Path(__file__).resolve().parents[1]),
                        str(root),
                        cut,
                    ],
                    timeout=10,
                )
                self.assertEqual(result.returncode, code)
                committed = cut == "reply"
                self.check_history(root, [b"old", b"next"] if committed else [b"old"])
                self.assertCountEqual(
                    [p.read_bytes() for p in (root / "files").iterdir()],
                    [b"old", b"ne" if cut == "stage" else b"next"],
                )
                if committed:
                    repo.publish("a", "log", b"last", expected=2, request="three")
                for _ in range(2):
                    self.assertEqual(
                        LocalRepository(root).publish(
                            "a", "log", b"next", expected=1, request="two"
                        ),
                        2,
                    )
                self.check_history(
                    root, [b"old", b"next"] + ([b"last"] if committed else [])
                )

    def test_stage(self) -> None:
        self.interrupt("stage", 71)

    def test_insert(self) -> None:
        self.interrupt("insert", 72)

    def test_reply(self) -> None:
        self.interrupt("reply", 73)

    def test_restore(self) -> None:
        root = self.base / "source"
        repo = LocalRepository.create(root)
        repo.publish("a", "log", b"old", expected=0, request="one")
        repo.publish("a", "log", b"next", expected=1, request="two")
        backup = copytree(root, self.base / "backup")
        index = root / "index.sqlite3"
        with closing(sqlite3.connect(index, autocommit=True)) as db:
            db.execute("DELETE FROM revisions WHERE number=1")
        with self.assertRaises(Unverified):
            repo.load("a", "log")
        index.write_bytes(index.read_bytes()[:128])
        with self.assertRaises(sqlite3.DatabaseError):
            LocalRepository(root).load("a", "log")
        restored = copytree(backup, self.base / "restore")
        for version in (2, 1, 2):
            LocalRepository(restored).migrate(version)
            self.assertEqual(LocalRepository(restored).version, version)
            self.check_history(restored, [b"old", b"next"])
        with closing(
            sqlite3.connect(restored / "index.sqlite3", autocommit=True)
        ) as db:
            db.execute("DELETE FROM revisions WHERE number=2")
        with self.assertRaisesRegex(AssertionError, "1 != 2"):
            self.check_history(restored, [b"old", b"next"])
        self.check_history(backup, [b"old", b"next"])
        self.assertEqual(index.stat().st_size, 128)

    def test_repair(self) -> None:
        root = self.base / "vault"
        vault = Replicas.create(root)
        item = vault.put(b"rain")
        vault.hold(item, "audit")
        vault.copy(item, "archive")
        hot = root / "hot" / item.digest
        hot.write_bytes(b"hail")
        with self.assertRaises(OSError):
            vault.copy(item, "hot")
        evidence = hot.rename(self.base / "damaged")
        self.assertEqual(vault.copy(item, "hot", limit=1), 1)
        self.assertEqual(Replicas(root).copy(item, "hot"), 3)
        self.assertEqual(hot.read_bytes(), b"rain")
        self.assertEqual(evidence.read_bytes(), b"hail")
        self.assertEqual([r.state for r in vault.inventory()], ["verified", "verified"])
        self.assertEqual(vault.preview_gc(()), [])
