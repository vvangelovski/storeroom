"""Standard library checks, also run in a cold interpreter with site disabled."""

import subprocess
import sys
import tomllib
import unittest
from dataclasses import replace
from fnmatch import fnmatchcase
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from typing import Any

from storeroom import core, evidence, outbox


class Values(unittest.TestCase):
    def test_artifact(self) -> None:
        start = core.Document("lab", "Fuzzweave/7")
        first, n = start.publish(b"AA", request="seed", expected=0)
        self.assertEqual((start.head, n), (0, 1))
        second, _ = first.publish(b"A", request="min", expected=1)
        latest, n = second.restore(1, request="recover", expected=2)
        self.assertEqual(n, 3)
        self.assertEqual(list(latest.history()), [3, 2, 1])
        self.assertEqual(
            [latest.read(i) for i in latest.history()], [b"AA", b"A", b"AA"]
        )
        self.assertEqual(latest.publish(b"AA", request="seed", expected=0), (latest, 1))
        self.assertEqual(latest.restore(1, request="recover", expected=2), (latest, 3))
        with self.assertRaises(core.Conflict):
            latest.restore(3, request="recover", expected=2)
        with self.assertRaises(core.Conflict):
            latest.publish(b"AA", request="recover", expected=2)
        with self.assertRaises(core.Conflict):
            latest.publish(b"B", request="seed", expected=0)
        with self.assertRaises(core.Conflict):
            latest.publish(b"AA", request="seed", expected=3)
        with self.assertRaises(core.Conflict):
            latest.publish(b"AA", request="other", expected=0)
        self.assertEqual(replace(latest, tenant="other").head, 0)
        for bad in [True, 0, -1, 4]:
            with self.assertRaises(LookupError):
                latest.read(bad)

    def test_integrity(self) -> None:
        digest = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        self.assertFalse(
            core.matches_content(b"x", size=True, digest=sha256(b"x").hexdigest())
        )
        self.assertTrue(core.matches_content(b"abc", size=3, digest=digest))
        self.assertFalse(core.matches_content(b"abc", size=4, digest=digest))
        self.assertFalse(core.matches_content(b"ABC", size=3, digest=digest))
        doc, _ = core.Document("t", "k").publish(b"abc", request="a", expected=0)
        object.__setattr__(doc._rows[0], "data", b"ABC")
        with self.assertRaises(core.Unverified):
            doc.read(1)
        with self.assertRaises(core.Unverified):
            doc.restore(1, request="b", expected=1)
        mutable: Any = bytearray(b"a")
        with self.assertRaises(TypeError):
            doc.publish(mutable, request="b", expected=1)
        with self.assertRaises(ValueError):
            core.Document(" ", "k")

    def test_old_paths(self) -> None:
        self.assertIs(core.publication_key, outbox.publication_key)
        self.assertEqual(core.publication_key.__module__, "storeroom.outbox")
        self.assertIs(core.evidence, evidence)
        self.assertEqual(core.evidence.Snapshot.__module__, "storeroom.evidence")
        snap: evidence.Snapshot = {"tenant": "x", "schema": 1, "revisions": {}}
        raw = b'{"revisions":{},"schema":1,"tenant":"x"}'
        self.assertEqual(core.evidence.encode(snap), raw)
        self.assertEqual(core.evidence.plan(snap, raw), [])
        with self.assertRaises(ValueError):
            core.evidence.plan(snap, raw + b" ")
        event = {"tenant": "x", "token": "t", "type": "revision.published"}
        self.assertEqual(
            core.publication_key("unit", event),
            ("unit", "x", "revision.published", "t"),
        )


class Isolation(unittest.TestCase):
    def test_selected_package(self) -> None:
        root = Path(__file__).resolve().parents[1]
        cfg = tomllib.loads((root / "pyproject.toml").read_text())
        self.assertEqual(cfg["project"]["dependencies"], [])
        extras = cfg["project"]["optional-dependencies"]
        for name in ("django", "s3", "azure", "gcs", "rest", "attachments"):
            self.assertIn("Django>=5.2,<7", extras[name])
        patterns = cfg["tool"]["setuptools"]["packages"]["find"]["include"]
        with TemporaryDirectory() as folder:
            for file in (root / "storeroom").rglob("*.py"):
                relative = file.relative_to(root)
                if any(
                    fnmatchcase(".".join(relative.parent.parts), p) for p in patterns
                ):
                    target = Path(folder) / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    copyfile(file, target)
            subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-S",
                    "-c",
                    COLD,
                    folder,
                    str(Path(__file__).resolve()),
                ],
                cwd=folder,
                check=True,
                timeout=8,
            )


COLD = """
import sys,runpy,unittest
assert sys.flags.no_site and not any('site-packages' in p for p in sys.path)
sys.path.insert(0,sys.argv[1])
class Guard:
    def find_spec(self,name,*args):
        top=name.split('.')[0]
        if top!='storeroom' and top not in sys.stdlib_module_names:
            raise RuntimeError('blocked '+name)
sys.meta_path.insert(0,Guard())
tests=runpy.run_path(sys.argv[2])
for leak in ['storeroom.models','slatedb']:
    with unittest.TestCase().assertRaisesRegex(RuntimeError,'blocked'):
        __import__(leak)
assert 'django' not in sys.modules
suite=unittest.defaultTestLoader.loadTestsFromTestCase(tests['Values'])
if not unittest.TextTestRunner().run(suite).wasSuccessful():raise SystemExit(1)
"""
