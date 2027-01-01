import io
import tarfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ci import check_archives, qualify
from storeroom.core.repository import LocalRepository
from storeroom.core.transfers import Grant


class QualificationTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "farm"
        self.repo = LocalRepository.create(self.path)

    def test_reference(self) -> None:
        rows = list(qualify.reference(qualify.TRACE))
        self.assertEqual(
            [x for x, _ in rows],
            [1, 2, 1, "conflict", 3, "conflict", 3, "conflict", "missing", 4],
        )
        self.assertEqual(rows[-1][1], (b"7 mm", b"8 mm", b"7 mm", b""))

    def test_wrong_receipt(self) -> None:
        with (
            patch.object(LocalRepository, "publish", return_value=2),
            self.assertRaisesRegex(AssertionError, "Trace"),
        ):
            qualify.compare(self.path)

    def test_matrix(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out):
            qualify.matrix()
        self.assertEqual(out.getvalue().count("grants passed"), 3)
        self.assertTrue(
            out.getvalue().endswith("Release held. Providers unverified.\n")
        )

    def test_noop_migration(self) -> None:
        qualify.compare(self.path)
        with (
            patch.object(LocalRepository, "migrate"),
            self.assertRaisesRegex(AssertionError, "Migration"),
        ):
            qualify.rehearse(self.path)

    def test_missing_grant_check(self) -> None:
        qualify.compare(self.path)
        with (
            patch.object(Grant, "check"),
            self.assertRaisesRegex(AssertionError, "PermissionError"),
        ):
            qualify.boundaries(self.path)

    def test_extra_reads(self) -> None:
        with (
            patch.object(qualify.Meter, "reads", 1),
            self.assertRaisesRegex(AssertionError, "budget"),
        ):
            qualify.budget(self.path)

    def test_archive_drift(self) -> None:
        wheel = self.root / "test.whl"
        source = self.root / "test.tar.gz"
        with zipfile.ZipFile(wheel, "w") as z:
            z.writestr("storeroom/__init__.py", b"changed")
        with self.assertRaisesRegex(ValueError, "Wheel payload"):
            check_archives.check(wheel, source)
        with zipfile.ZipFile(wheel, "w") as z:
            for path in (check_archives.ROOT / "storeroom").rglob("*"):
                if path.is_file() and "__pycache__" not in path.parts:
                    z.write(path, path.relative_to(check_archives.ROOT))
        with tarfile.open(source, "w:gz"):
            pass
        with self.assertRaisesRegex(ValueError, "Source payload"):
            check_archives.check(wheel, source)
