import io
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from storeroom.core import Conflict, Unverified
from storeroom.core.content import ContentId
from storeroom.core.repository import LocalRepository, SchemaError


class IdentityTests(unittest.TestCase):
    def test_exact_bytes(self) -> None:
        self.assertEqual(
            ContentId.from_bytes(b"abc"),
            ContentId(
                3, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
            ),
        )
        self.assertNotEqual(
            ContentId.from_bytes(b"a\n"), ContentId.from_bytes(b"a\r\n")
        )
        for size, digest in [
            (True, "a" * 64),
            (-1, "a" * 64),
            (0, "A" * 64),
            (0, "0" * 63),
        ]:
            with self.assertRaises(ValueError):
                ContentId(size, digest)

    def test_stream(self) -> None:
        class Short(io.BytesIO):
            def read(self, size: int | None = -1) -> bytes:
                if size != 4:
                    raise AssertionError("unbounded read")
                return super().read(2)

        stream = Short(b"xabcde")
        stream.seek(1)
        for expected in [b"abcde", b""]:
            self.assertEqual(
                ContentId.from_stream(stream, chunk_size=4),
                ContentId.from_bytes(expected),
            )
        for bad in [True, 0, -1]:
            with self.assertRaises(ValueError):
                ContentId.from_stream(stream, chunk_size=bad)
        with (
            patch.object(stream, "read", return_value=None),
            self.assertRaises(TypeError),
        ):
            ContentId.from_stream(stream)


class SharedTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "store"
        self.repo = LocalRepository.create(self.root, deduplicate=True)
        self.files = self.root / "files"
        self.identity = ContentId.from_bytes(b"tea")
        self.repo.publish("north", "a", b"tea", request="x", expected=0)
        self.path = next(self.files.iterdir())

    def test_immutable(self) -> None:
        with patch("storeroom.core.repository.uuid4") as generate:
            generate.return_value.hex = self.path.name
            with self.assertRaises(FileExistsError):
                self.repo.publish("north", "a", b"new", request="y", expected=1)
        self.assertEqual(self.path.read_bytes(), b"tea")
        self.assertEqual(self.repo.load("north", "a").head, 1)
        self.assertEqual(self.repo.references("north", ContentId.from_bytes(b"new")), 0)

    def test_isolation(self) -> None:
        tenant = "../south"
        self.assertEqual(self.repo.references(tenant, self.identity), 0)
        for operation in (self.repo.verify, self.repo.quarantine):
            with self.assertRaises(LookupError):
                operation(tenant, self.identity)
        self.repo.publish(tenant, "a", b"tea", request="x", expected=0)
        self.assertEqual(len(list(self.files.iterdir())), 2)
        self.path.write_bytes(b"mud")
        self.repo.quarantine("north", self.identity)
        self.assertEqual(self.repo.load(tenant, "a").read(1), b"tea")
        self.assertEqual(self.repo.references(tenant, self.identity), 1)

    def test_reuse(self) -> None:
        with patch.object(self.repo, "_write", side_effect=AssertionError):
            self.repo.publish("north", "b", b"tea", request="x", expected=0)
            self.repo.restore("north", "a", 1, request="y", expected=1)
        self.assertEqual(len(list(self.files.iterdir())), 1)
        self.assertEqual(
            LocalRepository(self.root).references("north", self.identity), 3
        )

    def test_counts(self) -> None:
        self.repo.publish("north", "a", b"new", request="y", expected=1)
        self.repo.publish("north", "a", b"tea", request="x", expected=0)
        self.assertEqual(self.repo.references("north", self.identity), 1)
        self.repo.restore("north", "a", 1, request="z", expected=2)
        self.repo.restore("north", "a", 1, request="z", expected=2)
        self.assertEqual(self.repo.references("north", self.identity), 2)

    def test_corruption(self) -> None:
        for value in (b"pea", b"", None):
            if value is None:
                self.path.unlink()
            else:
                self.path.write_bytes(value)
            with self.assertRaises(Unverified):
                self.repo.verify("north", self.identity)
            with self.assertRaises(Unverified):
                self.repo.load("north", "a")
            with self.assertRaises(Unverified):
                self.repo.publish("north", "b", b"tea", request="x", expected=0)
            self.assertEqual(self.repo.references("north", self.identity), 1)

    def test_repair(self) -> None:
        self.repo.publish("north", "b", b"tea", request="x", expected=0)
        with self.assertRaises(Unverified):
            self.repo.repair("north", self.identity, b"tea")
        for _ in range(2):
            self.repo.quarantine("north", self.identity)
        with self.assertRaises(Unverified):
            self.repo.publish("north", "c", b"tea", request="x", expected=0)
        self.path.write_bytes(b"pea")
        with self.assertRaises(Unverified):
            self.repo.repair("north", self.identity, b"pea")
        with (
            patch.object(self.repo, "_write", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.repo.repair("north", self.identity, b"tea")
        other = LocalRepository(self.root)
        with self.assertRaisesRegex(Unverified, "Quarantined"):
            other.load("north", "a")
        other.repair("north", self.identity, b"tea")
        self.repo.verify("north", self.identity)
        for key in ("a", "b"):
            self.assertEqual(self.repo.load("north", key).read(1), b"tea")
        self.assertEqual(self.path.read_bytes(), b"pea")
        self.assertEqual(self.repo.references("north", self.identity), 2)

    def test_duplicate_writers(self) -> None:
        other = LocalRepository(self.root)
        head = other.load("north", "b").head
        self.repo.publish("north", "b", b"tea", request="first", expected=head)
        self.assertEqual(
            other.publish("north", "b", b"tea", request="first", expected=head), 1
        )
        with self.assertRaises(Conflict):
            other.publish("north", "b", b"tea", request="second", expected=head)
        self.assertEqual(
            other.publish("north", "b", b"tea", request="second", expected=1), 2
        )
        self.assertEqual(len(list(self.files.iterdir())), 1)
        self.assertEqual(self.repo.references("north", self.identity), 3)

    def test_schema_boundary(self) -> None:
        with self.assertRaises(SchemaError):
            self.repo.migrate(2)
        self.assertEqual(self.repo.version, 3)
        old = LocalRepository.create(self.root.parent / "legacy")
        with self.assertRaises(SchemaError):
            old.references("north", self.identity)

    def test_abort_after_write(self) -> None:
        identity = ContentId.from_bytes(b"rice")
        with (
            patch.object(self.repo, "_read", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.repo.publish("north", "b", b"rice", request="y", expected=0)
        self.assertEqual(self.repo.references("north", identity), 0)
        with self.assertRaises(LookupError):
            self.repo.verify("north", identity)
        self.repo.publish("north", "b", b"rice", request="y", expected=0)
        self.assertEqual(self.repo.references("north", identity), 1)
