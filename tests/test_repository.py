import sqlite3
import subprocess
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from storeroom.core import Conflict, Unverified
from storeroom.core.repository import LocalRepository, Repository, SchemaError

ROOT = Path(__file__).resolve().parents[1]


def cold(source: str, root: Path) -> int:
    return subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            "-B",
            "-c",
            "import sys; sys.path.insert(0,sys.argv[1])\n" + source,
            str(ROOT),
            str(root),
        ],
        timeout=10,
    ).returncode


class LocalTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "store #1"
        self.repo = LocalRepository.create(self.root)
        self.files = self.root / "files"
        self.db = self.root / "index.sqlite3"

    def test_isolated_import(self) -> None:
        self.assertEqual(
            cold(
                """
from storeroom.core.repository import LocalRepository
repo = LocalRepository(sys.argv[2])
assert repo.publish("a","b",b"",request="c",expected=0)==1
assert repo.load("a","b").read(1)==b""
assert not {"django","rooms","atlas","fuzzweave","duckdb","pyarrow","playwright"} & sys.modules.keys()
""",
                self.root,
            ),
            0,
        )

    def test_contract(self) -> None:
        repo: Repository = self.repo
        old = repo.load("a", "b")
        self.assertEqual(repo.publish("a", "b", b"tea", request="c", expected=0), 1)
        self.assertEqual(old.head, 0)
        self.assertEqual(repo.restore("a", "b", 1, request="d", expected=1), 2)
        self.assertEqual(list(repo.load("a", "b").history()), [2, 1])
        with self.assertRaises(LookupError):
            repo.restore("a", "b", True, request="e", expected=2)

    def test_private_paths(self) -> None:
        for tenant in ("north", "south"):
            self.repo.publish(
                tenant, "../../tea", tenant.encode(), request="a", expected=0
            )
            self.assertEqual(
                LocalRepository(self.root).load(tenant, "../../tea").read(1),
                tenant.encode(),
            )
        self.assertEqual(len(list(self.files.iterdir())), 2)
        with self.assertRaises(FileExistsError):
            LocalRepository.create(self.root)

    def test_receipt(self) -> None:
        self.repo.publish("a", "b", b"tea", request="x", expected=0)
        path = next(self.files.iterdir())
        path.write_bytes(b"pea")
        with self.assertRaises(Unverified):
            self.repo.load("a", "b")
        path.unlink()
        with self.assertRaises(Unverified):
            self.repo.restore("a", "b", 1, request="y", expected=1)

    def test_metadata(self) -> None:
        self.repo.publish("a", "b", b"tea", request="x", expected=0)
        with closing(sqlite3.connect(self.db, autocommit=True)) as db:
            self.assertEqual(
                db.execute("SELECT number, request, size FROM revisions").fetchall(),
                [(1, "x", 3)],
            )
            db.execute("UPDATE revisions SET file='../index.sqlite3'")
        with self.assertRaises(Unverified):
            self.repo.load("a", "b")

    def test_atomic(self) -> None:
        with patch("storeroom.core.repository.os.fsync", side_effect=OSError):
            with self.assertRaises(OSError):
                self.repo.publish("a", "b", b"tea", request="x", expected=0)
        self.assertEqual(self.repo.load("a", "b").head, 0)
        self.assertEqual(
            self.repo.publish("a", "b", b"tea", request="x", expected=0), 1
        )

    def test_competing_edits(self) -> None:
        other = LocalRepository(self.root)
        head = other.load("a", "b").head
        self.repo.publish("a", "b", b"tea", request="x", expected=head)
        with self.assertRaises(Conflict):
            other.publish("a", "b", b"rice", request="y", expected=head)
        self.assertEqual(other.load("a", "b").read(1), b"tea")
        self.assertEqual(len(list(self.files.iterdir())), 1)

    def test_retry(self) -> None:
        self.repo.publish("a", "b", b"tea", request="x", expected=0)
        self.repo.restore("a", "b", 1, request="y", expected=1)
        self.repo.restore("a", "b", 1, request="z", expected=2)
        repo = LocalRepository(self.root)
        self.assertEqual(repo.publish("a", "b", b"tea", request="x", expected=0), 1)
        self.assertEqual(repo.restore("a", "b", 1, request="y", expected=1), 2)
        with self.assertRaises(Conflict):
            repo.restore("a", "b", 2, request="z", expected=2)
        for data, request, expected in [
            (b"tea", "z", 2),
            (b"tea", "x", 1),
            (b"pea", "x", 0),
        ]:
            with self.assertRaises(Conflict):
                repo.publish("a", "b", data, request=request, expected=expected)
        self.assertEqual(len(list(self.files.iterdir())), 3)

    def test_crash_replay(self) -> None:
        for phase in (73, 74):
            code = """
import os
from contextlib import contextmanager
from storeroom.core.repository import LocalRepository
repo = LocalRepository(sys.argv[2])
transaction = repo._transaction
@contextmanager
def interrupt(**options):
    with transaction(**options) as db:
        yield db
        if phase == 73:
            os._exit(73)
    os._exit(74)
repo._transaction = interrupt
repo.publish("a",str(phase),b"tea",request="x",expected=0)
"""
            self.assertEqual(cold(f"phase={phase}\n" + code, self.root), phase)
            repo = LocalRepository(self.root)
            self.assertEqual(repo.load("a", str(phase)).head, phase - 73)
            self.assertEqual(
                repo.publish("a", str(phase), b"tea", request="x", expected=0), 1
            )
            self.assertEqual(repo.load("a", str(phase)).read(1), b"tea")

    def test_migration(self) -> None:
        self.repo.publish("a", "b", b"tea", request="x", expected=0)
        for target in (1, 1, 2, 1, 2):
            self.repo.migrate(target)
            repo = LocalRepository(self.root)
            self.assertEqual(repo.version, target)
            self.assertEqual(repo.publish("a", "b", b"tea", request="x", expected=0), 1)
            with closing(sqlite3.connect(self.db)) as db:
                self.assertEqual(
                    db.execute(
                        "SELECT count(*) FROM sqlite_master WHERE name='restore_sources'"
                    ).fetchone(),
                    (target - 1,),
                )
        with closing(sqlite3.connect(self.db, autocommit=True)) as db:
            db.execute("PRAGMA user_version=99")
        with self.assertRaises(SchemaError):
            self.repo.migrate(1)

    def test_migration_rollback(self) -> None:
        self.repo.migrate(1)
        from storeroom.core.repository import _upgrade

        def fail_after_ddl(db: sqlite3.Connection) -> None:
            _upgrade(db)
            raise OSError("interrupted before commit")

        with patch("storeroom.core.repository._upgrade", side_effect=fail_after_ddl):
            with self.assertRaises(OSError):
                self.repo.migrate(2)
        self.assertEqual(self.repo.version, 1)
        self.repo.migrate(2)
