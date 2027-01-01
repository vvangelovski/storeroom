"""Bounded local schedules checked against both serial histories."""

import sqlite3
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from multiprocessing import get_context
from multiprocessing.connection import Connection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import TestCase
from unittest.mock import patch

from ci.qualify import Edit, history, reference
from storeroom.core import Conflict
from storeroom.core.repository import LocalRepository

FIRST: Edit = ("a", 0, b"one")
OTHER: Edit = ("b", 0, b"two")


def attempt(repo: LocalRepository, edit: Edit) -> int | str:
    request, expected, data = edit
    assert isinstance(data, bytes)
    try:
        return repo.publish("farm", "rain", data, request=request, expected=expected)
    except Conflict:
        return "conflict"


def child(path: Path, pipe: Connection) -> None:
    with pipe:
        repo = LocalRepository(path)
        pipe.send("ready")
        if not pipe.poll(10) or pipe.recv() != "start":
            raise TimeoutError
        pipe.send(attempt(repo, OTHER))


class Ordering(TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "notes"
        self.repo = LocalRepository.create(self.path)

    def check_order(
        self, right: Edit, left_result: int | str, right_result: int | str
    ) -> None:
        (a, _), (b, ab) = reference((FIRST, right))
        (c, _), (d, ba) = reference((right, FIRST))
        reopened = LocalRepository(self.path)
        rows = history(reopened)
        self.assertIn((left_result, right_result, rows), [(a, b, ab), (d, c, ba)])
        self.assertEqual(attempt(reopened, FIRST), left_result)
        self.assertEqual(attempt(reopened, right), right_result)
        self.assertEqual(history(reopened), rows)

    def race(self, right: Edit) -> None:
        gate = Barrier(2, timeout=10)
        connect = sqlite3.connect

        def synchronized(
            database: str, *, uri: bool, autocommit: bool
        ) -> sqlite3.Connection:
            db = connect(database, uri=uri, autocommit=autocommit)
            try:
                gate.wait()
            except Exception:
                db.close()
                raise
            return db

        other = LocalRepository(self.path)
        with (
            patch.object(sqlite3, "connect", synchronized),
            ThreadPoolExecutor(1) as pool,
        ):
            second = pool.submit(attempt, other, right)
            first = attempt(self.repo, FIRST)
            result = second.result(timeout=15)
        self.check_order(right, first, result)

    def test_connections(self) -> None:
        self.race(OTHER)

    def test_duplicate(self) -> None:
        self.repo.migrate(1)
        self.race(FIRST)

    def test_changed_intent(self) -> None:
        self.race(("a", 0, b"two"))
        self.assertEqual(
            attempt(self.repo, ("a", 1, history(self.repo)[0])), "conflict"
        )
        with self.assertRaises(Conflict):
            self.repo.restore("farm", "rain", 1, request="restore", expected=0)
        self.assertEqual(len(history(self.repo)), 1)

    def test_processes(self) -> None:
        ctx = get_context("spawn")
        parent, remote = ctx.Pipe()
        with (
            parent,
            remote,
            closing(ctx.Process(target=child, args=(self.path, remote))) as process,
        ):
            process.start()
            remote.close()
            try:
                self.assertTrue(parent.poll(10))
                self.assertEqual(parent.recv(), "ready")
                parent.send("start")
                first = attempt(self.repo, FIRST)
                self.assertTrue(parent.poll(10))
                result = parent.recv()
                process.join(10)
                self.assertEqual(process.exitcode, 0)
            finally:
                if process.is_alive():
                    process.kill()
                    process.join(5)
        self.check_order(OTHER, first, result)

    def test_busy(self) -> None:
        connect = sqlite3.connect
        statements: list[str] = []

        def traced(database: str, *, uri: bool, autocommit: bool) -> sqlite3.Connection:
            db = connect(database, uri=uri, autocommit=autocommit, timeout=0.05)
            db.set_trace_callback(statements.append)
            return db

        for lock, blocked in (
            ("BEGIN IMMEDIATE", "BEGIN IMMEDIATE"),
            ("BEGIN", "COMMIT"),
        ):
            statements.clear()
            with self.subTest(lock=lock), TemporaryDirectory() as temp:
                root = Path(temp) / "shared"
                repo = LocalRepository.create(root, deduplicate=True)
                with closing(
                    connect(root / "index.sqlite3", autocommit=True)
                ) as holder:
                    holder.execute(lock)
                    holder.execute("SELECT * FROM revisions").fetchall()
                    with patch.object(sqlite3, "connect", traced):
                        with self.assertRaises(sqlite3.OperationalError) as error:
                            attempt(repo, FIRST)
                    self.assertEqual(
                        error.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY
                    )
                    self.assertEqual(statements[-1], blocked)
                    holder.execute("ROLLBACK")
                self.assertEqual(history(LocalRepository(root)), ())
                self.assertEqual(attempt(repo, FIRST), 1)
                self.assertEqual(attempt(repo, FIRST), 1)
                self.assertEqual(history(LocalRepository(root)), (b"one",))

    def test_reader(self) -> None:
        self.assertEqual(attempt(self.repo, FIRST), 1)
        reader = LocalRepository(self.path)
        snapshots = []
        transaction = self.repo._transaction

        @contextmanager
        def observe(*, write: bool) -> Iterator[sqlite3.Connection]:
            with transaction(write=write) as db:
                yield db
                self.assertEqual(
                    db.execute("SELECT count(*) FROM revisions").fetchone(), (2,)
                )
                snapshots.append(reader.load("farm", "rain"))

        with patch.object(self.repo, "_transaction", observe):
            self.assertEqual(attempt(self.repo, ("b", 1, b"two")), 2)
        self.assertEqual(history(reader), (b"one", b"two"))
        self.assertEqual(snapshots[0].head, 1)
        self.assertEqual(snapshots[0].read(1), b"one")
