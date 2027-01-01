import errno
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from storeroom.core import Unverified
from storeroom.core.faults import (
    DrillFailure,
    _append,
    _contend,
    _Full,
    _inspect,
    _recover_index,
    _retry,
    _Short,
    _terminate,
    run_drill,
)
from storeroom.core.repository import LocalRepository


class FaultTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "store"
        self.repo = LocalRepository.create(self.root)
        _append(self.repo, 1)

    def test_schedule(self) -> None:
        report = run_drill(1)
        self.assertEqual(report, run_drill(1))
        self.assertEqual(
            report.events,
            (
                "short write rejected",
                "lost reply replayed",
                "full disk rolled back",
                "index restored",
                "process exit recovered",
                "busy and stale writers rejected",
            ),
        )

    def test_short(self) -> None:
        for shared in (False, True):
            repo = _Short.create(self.root.parent / str(shared), deduplicate=shared)
            with self.assertRaisesRegex(OSError, "Incomplete"):
                _append(repo, 1)
            self.assertEqual(repo.load("north", "rain").head, 0)

    def test_timeout(self) -> None:
        _retry(self.repo, 2)
        self.assertEqual(_inspect(self.root, 2, []).orphan_files, 0)
        with patch.object(
            self.repo, "publish", side_effect=TimeoutError("other")
        ) as publish:
            with self.assertRaisesRegex(TimeoutError, "other"):
                _retry(self.repo, 3)
            publish.assert_called_once()

    def test_full(self) -> None:
        with self.assertRaises(OSError) as exc:
            _append(_Full(self.root), 2)
        self.assertEqual(exc.exception.errno, errno.ENOSPC)
        self.assertEqual(_inspect(self.root, 1, []).orphan_bytes, 1)
        self.assertEqual(_append(self.repo, 2), 2)

    def test_index(self) -> None:
        _append(self.repo, 2)
        _recover_index(self.root)
        self.assertTrue(
            (self.root.parent / "damaged").read_bytes().startswith(b"broken")
        )
        self.assertEqual(_append(self.repo, 2), 2)

    def test_exit(self) -> None:
        _append(self.repo, 2)
        _terminate(self.root)
        self.assertEqual(_inspect(self.root, 2, []).orphan_bytes, 4)

    def test_contention(self) -> None:
        _append(self.repo, 2)
        _contend(self.root)
        self.assertEqual(_inspect(self.root, 3, []).orphan_files, 0)

    def test_bounds(self) -> None:
        for invalid in (False, True, 0, -1, 13, 100000):
            with self.assertRaises(ValueError):
                run_drill(invalid)
        self.assertEqual(run_drill(12).revisions, 15)

    def test_damage(self) -> None:
        next((self.root / "files").iterdir()).write_bytes(b"0 mm")
        with self.assertRaises(Unverified):
            _inspect(self.root, 1, [])

    def test_missing_reference(self) -> None:
        with closing(
            sqlite3.connect(self.root / "index.sqlite3", autocommit=True)
        ) as db:
            db.execute("DELETE FROM revisions")
        with self.assertRaises(DrillFailure):
            _inspect(self.root, 1, [])

    def test_operator(self) -> None:
        report = run_drill()
        self.assertEqual(
            (report.revisions, report.orphan_files, report.orphan_bytes), (6, 3, 6)
        )
