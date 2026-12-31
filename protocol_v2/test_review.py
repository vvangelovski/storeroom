import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .local import Blocked, Fixture
from .replay import LOCAL, replay


class Review(unittest.TestCase):
    def test_self_replay(self) -> None:
        _, count = replay(LOCAL)
        self.assertEqual(count, 10 * 14 + 13 * 4 + 6)

    def test_duplicate_history_field(self) -> None:
        with TemporaryDirectory() as tmp:
            f = Fixture(Path(tmp), create=True)
            try:
                raw = f.h.execute("SELECT entry FROM log").fetchone()[0]
                with f.h:
                    f.h.execute(
                        "UPDATE log SET entry=?", ('{"kind":"compensate",' + raw[1:],)
                    )
                with self.assertRaises(Blocked):
                    f.read()
            finally:
                f.close()

    def test_lost_fence(self) -> None:
        with TemporaryDirectory() as tmp:
            f = Fixture(Path(tmp), create=True)
            try:
                with (
                    patch.object(f, "_finish", side_effect=OSError),
                    self.assertRaises(OSError),
                ):
                    f.compensate()
                self.assertEqual(f.state()[2], 1)
                with f.w:
                    f.w.execute("UPDATE state SET busy=NULL")
                for action in (f.read, f.status, f.compensate):
                    with self.assertRaises(Blocked):
                        action()
            finally:
                f.close()
