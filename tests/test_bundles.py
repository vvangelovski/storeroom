import os
import re
import subprocess
import sys
import unittest
from dataclasses import FrozenInstanceError
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from storeroom.core import Conflict, Document, Unverified
from storeroom.core.bundles import Draft, Manifest, Snapshot
from storeroom.core.content import ContentId


class Pieces(BytesIO):
    def read(self, size: int | None = -1) -> bytes:
        assert size is not None and 0 <= size <= 65536
        return super().read(min(1000, size))


class Bundles(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "run"
        self.d = Draft.create(self.root, "lab")

    def test_schema(self) -> None:
        self.d.stage("empty", BytesIO())
        m = self.d.manifest
        self.assertEqual(Manifest.decode(m.encode()), m)
        for raw in (
            b'[2,"lab",[]]',
            b'[true,"lab",[]]',
            b"{}",
            b"[]",
            m.encode().replace(b",0,", b",false,"),
            m.encode().replace(b"null,null", b"null,1"),
        ):
            with self.assertRaises(ValueError):
                Manifest.decode(raw)

    def test_names(self) -> None:
        for name in (
            "",
            "..",
            "../x",
            "a/b",
            r"a\b",
            "D:x",
            "aux.txt",
            "con",
            "com1.csv",
            "a.",
            "a\0",
            "A",
            "é",
            "a" * 121,
        ):
            with self.assertRaises(ValueError):
                self.d.stage(name, BytesIO())
        self.d.stage("run-1.csv", BytesIO())
        with self.assertRaises(Conflict):
            self.d.stage("run-1.csv", BytesIO(b"new"))

    def test_stream(self) -> None:
        source = Pieces(b"x" * 70000)
        source.seek(1)
        self.d.stage("a", source)
        self.assertFalse(source.closed)
        self.assertEqual(self.d.publish().read("a"), b"x" * 69999)

    def test_failed_stage(self) -> None:
        self.d.stage("a", BytesIO(b"a"))
        stream = BytesIO()
        with (
            patch.object(stream, "read", side_effect=[b"x", OSError]),
            self.assertRaises(OSError),
        ):
            self.d.stage("b", stream)
        self.assertEqual(len(Draft.resume(self.root, "lab").manifest.entries), 1)

    def test_pin(self) -> None:
        doc, _ = Document("lab", "rain").publish(b"3", request="a", expected=0)
        doc, _ = doc.publish(b"4", request="b", expected=1)
        for rev in (0, True, 3):
            with self.assertRaises(LookupError):
                self.d.pin("a", doc, rev)
        with self.assertRaises(LookupError):
            self.d.pin("a", Document("other", "rain"), 1)
        self.d.pin("a", doc, 1)
        shot = self.d.publish()
        self.assertEqual(shot.read("a"), b"3")
        self.assertEqual(shot.manifest.entries[0].revision, 1)

    def test_publication(self) -> None:
        with self.assertRaises(ValueError):
            self.d.publish()
        self.d.stage("a", BytesIO())
        receipt = self.d.manifest.receipt
        with (
            patch.object(os, "rename", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.d.publish()
        with self.assertRaises(FileNotFoundError):
            Snapshot.open(self.root, "lab", receipt)
        self.d.publish()
        self.assertEqual(Snapshot.open(self.root, "lab", receipt).read("a"), b"")

    def test_read_only(self) -> None:
        self.d.stage("a", BytesIO())
        shot = self.d.publish()
        with self.assertRaises(FrozenInstanceError):
            shot.manifest.entries = ()  # type: ignore[misc]
        with self.assertRaises(FileNotFoundError):
            self.d.stage("b", BytesIO())
        with self.assertRaises(FileNotFoundError):
            self.d.abort()
        with self.assertRaises(LookupError):
            shot.read("b")
        with self.assertRaises(LookupError):
            Snapshot.open(self.root, "other", shot.manifest.receipt)

    def test_resume_abort(self) -> None:
        e = self.d.stage("a", BytesIO())
        with self.assertRaises(LookupError):
            Draft.resume(self.root, "other")
        other = Draft.resume(self.root, "lab")
        other.stage("b", BytesIO())
        other.abort()
        self.assertFalse((self.root / e.content.digest).exists())
        with self.assertRaises(FileNotFoundError):
            self.d.publish()

    def test_tampering(self) -> None:
        e = self.d.stage("a", BytesIO(b"a"))
        path = self.root / e.content.digest
        path.write_bytes(b"b")
        with self.assertRaises(Unverified):
            self.d.publish()
        path.write_bytes(b"a")
        shot = self.d.publish()
        path.write_bytes(b"b")
        with self.assertRaises(Unverified):
            shot.read("a")
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            Snapshot.open(self.root, "lab", shot.manifest.receipt)

    def test_manifest_tampering(self) -> None:
        self.d.stage("a", BytesIO())
        shot = self.d.publish()
        path = self.root / "published"
        raw = shot.manifest.encode().replace(b'"a"', b'"b"')
        for header in (b"x" * 64, ContentId.from_bytes(raw).digest.encode()):
            path.write_bytes(header + raw)
            with self.assertRaises(Unverified):
                Snapshot.open(self.root, "lab", shot.manifest.receipt)

    def test_transfer(self) -> None:
        doc, _ = Document("lab", "samples").publish(b"12", request="a", expected=0)
        self.d.pin("values", doc, 1)
        self.d.stage("empty", BytesIO())
        self.d.stage("total", BytesIO(b"12"))
        shot = self.d.publish()
        out = BytesIO()
        shot.export(out)
        copied = Snapshot.from_export(
            self.root.parent / "copy",
            "lab",
            shot.manifest.receipt,
            Pieces(out.getvalue()),
        )
        self.assertEqual(copied.manifest, shot.manifest)
        self.assertEqual(copied.read("total"), b"12")
        self.assertEqual(copied.read("empty"), b"")

    def test_reject_transfer(self) -> None:
        self.d.stage("a", BytesIO(b"abc"))
        self.d.stage("b", BytesIO(b"def"))
        shot = self.d.publish()
        out = BytesIO()
        shot.export(out)
        raw = out.getvalue()
        for i, data in enumerate(
            (raw[:-1], raw + b"x", raw[:-1] + b"x", b"x" + raw[1:])
        ):
            path = self.root.parent / str(i)
            with self.assertRaises(Unverified):
                Snapshot.from_export(path, "lab", shot.manifest.receipt, BytesIO(data))
            self.assertFalse((path / "published").exists())
        with self.assertRaises(FileExistsError):
            Snapshot.from_export(self.root, "lab", shot.manifest.receipt, BytesIO(raw))

    def test_experiment_tutorial(self) -> None:
        checkout = Path(__file__).resolve().parents[1]
        lesson = (checkout / "docs/experiment.md").read_text(encoding="utf-8")
        blocks = re.findall(r"python -I - <<'PY'\n(.*?)\nPY\n", lesson, re.S)
        for block, expected in zip(
            blocks,
            ["pinned 1 current 2", "saved 12 mm", "reproduced 12 mm"],
            strict=True,
        ):
            result = subprocess.run(
                [sys.executable, "-I", "-S", "-"],
                input=f"import sys; sys.path.insert(0,{str(checkout)!r})\n" + block,
                cwd=self.root.parent,
                text=True,
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), expected)
