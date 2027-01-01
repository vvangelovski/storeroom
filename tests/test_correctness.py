"""Offline cross-checks using disposable histories and independent receipts."""

import sqlite3
import subprocess
import sys
import unittest
from contextlib import closing
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from ci.qualify import TRACE, reference
from storeroom.core import Conflict, Unverified
from storeroom.core.bundles import Draft, Snapshot
from storeroom.core.collections import Collection
from storeroom.core.content import ContentId
from storeroom.core.repository import LocalRepository, SchemaError
from storeroom.core.transfers import Grant, Transfers, Upload


class Correctness(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_isolated_imports(self) -> None:
        checkout = Path(__file__).resolve().parents[1]
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-S",
                "-B",
                "-c",
                """
import importlib, pkgutil, sys
sys.path.insert(0, sys.argv[1])
import storeroom.core as core
for module in pkgutil.walk_packages(core.__path__, core.__name__ + "."):
    importlib.import_module(module.name)
extra = {name.split('.')[0] for name in sys.modules} - sys.stdlib_module_names
assert extra <= {'storeroom', '__main__', '_frozen_importlib', '_frozen_importlib_external'}, extra
""",
                str(checkout),
            ],
            cwd=self.root,
            timeout=10,
            check=True,
        )

    def test_scoped_histories(self) -> None:
        for version in (1, 2, 3):
            path = self.root / str(version)
            repo = LocalRepository.create(path, deduplicate=version == 3)
            if version == 1:
                repo.migrate(1)
            for tenant, key in (("A", "X"), ("a", "x")):
                repo.publish(tenant, key, b"private", request="first", expected=0)
            edits = TRACE + (
                ("chain", 4, 3),
                ("chain", 4, 1),
                ("chain", 4, 3),
                ("zero", 5, 0),
            )
            for (token, base, value), (want, rows) in zip(
                edits, reference(edits), strict=True
            ):
                outcome: int | str
                try:
                    if isinstance(value, int):
                        outcome = repo.restore(
                            "A", "x", value, request=token, expected=base
                        )
                    else:
                        outcome = repo.publish(
                            "A", "x", value, request=token, expected=base
                        )
                except Conflict:
                    outcome = "conflict"
                except LookupError:
                    outcome = "missing"
                repo = LocalRepository(path)
                self.assertEqual(outcome, want)
                note = repo.load("A", "x")
                self.assertEqual(list(note.history()), list(range(len(rows), 0, -1)))
                self.assertEqual(
                    tuple(note.read(i) for i in reversed(note.history())), rows
                )
                for tenant, key in (("A", "X"), ("a", "x")):
                    other = repo.load(tenant, key)
                    self.assertEqual((other.head, other.read(1)), (1, b"private"))

    def test_quarantine_scope(self) -> None:
        repo = LocalRepository.create(self.root / "shared", deduplicate=True)
        for tenant in ("a", "b"):
            repo.publish(tenant, "x", b"x", request="same", expected=0)
        identity = ContentId.from_bytes(b"x")
        repo.quarantine("a", identity)
        with self.assertRaises(Unverified):
            repo.load("a", "x")
        with self.assertRaises(Unverified):
            repo.repair("b", identity, b"x")
        self.assertEqual(repo.load("b", "x").read(1), b"x")
        self.assertEqual(repo.references("b", identity), 1)

    def test_invalid_request_on_reopen(self) -> None:
        path = self.root / "notes"
        repo = LocalRepository.create(path)
        repo.publish("a", "x", b"x", request="one", expected=0)
        with closing(sqlite3.connect(path / "index.sqlite3")) as db, db:
            db.execute("UPDATE revisions SET request=' '")
        with self.assertRaises(Unverified):
            repo.load("a", "x")

    def test_repository_link(self) -> None:
        path = self.root / "notes"
        LocalRepository.create(path)
        alias = self.root / "alias"
        alias.symlink_to(path, target_is_directory=True)
        with self.assertRaises(SchemaError):
            LocalRepository(alias)

    def test_collection_link(self) -> None:
        store = Collection.create(self.root / "db")
        alias = self.root / "alias"
        alias.symlink_to(store.path)
        with self.assertRaises(SchemaError):
            Collection(alias).snapshot()

    def test_staging_link(self) -> None:
        path = self.root / "sessions"
        repo = LocalRepository.create(self.root / "notes")
        transfers = Transfers(repo, path, quota=1, clock=lambda: 0)
        target = path.rename(self.root / "other")
        path.symlink_to(target)
        upload = Upload("a", "x", "r", 0, 1, sha256(b"x").hexdigest())
        with self.assertRaises(SchemaError):
            transfers.exchange(Grant("a", "x", "upload", 1), upload, "resume")
        with self.assertRaises(SchemaError):
            Transfers(repo, path, quota=1)

    def test_bundle_wire(self) -> None:
        draft = Draft.create(self.root / "bundle", "lab")
        draft.stage("x", BytesIO(b"abc"))
        shot = draft.publish()
        raw = (
            b'[1,"lab",[["x",3,"'
            + sha256(b"abc").hexdigest().encode()
            + b'",null,null]]]'
        )
        receipt = ContentId(len(raw), sha256(raw).hexdigest())
        self.assertEqual(shot.manifest.receipt, receipt)
        out = BytesIO()
        shot.export(out)
        self.assertEqual(out.getvalue(), raw + b"abc")
        dest = self.root / "copy"
        with self.assertRaises(LookupError):
            Snapshot.from_export(dest, "other", receipt, BytesIO(out.getvalue()))
        self.assertFalse(dest.exists())

    def test_payload_link(self) -> None:
        draft = Draft.create(self.root / "bundle", "lab")
        entry = draft.stage("x", BytesIO(b"x"))
        shot = draft.publish()
        path = draft.root / entry.content.digest
        path.symlink_to(path.rename(self.root / "external"))
        for operation in (
            lambda: shot.read("x"),
            lambda: shot.export(BytesIO()),
            lambda: Snapshot.open(draft.root, "lab", shot.manifest.receipt),
        ):
            with self.subTest(operation=operation), self.assertRaises(Unverified):
                operation()

    def test_manifest_link(self) -> None:
        draft = Draft.create(self.root / "bundle", "lab")
        path = draft.root / "draft"
        path.symlink_to(path.rename(self.root / "outside"))
        with self.assertRaises(Unverified):
            draft.stage("x", BytesIO(b"x"))

    def test_terminal_state(self) -> None:
        for state in ("published", "aborted"):
            draft = Draft.create(self.root / state, "lab")
            draft.stage("x", BytesIO(b"x"))
            saved = (draft.root / "draft").read_bytes()
            if state == "published":
                draft.publish()
            else:
                draft.abort()
            (draft.root / "draft").write_bytes(saved)
            with self.subTest(state=state), self.assertRaises(Unverified):
                draft.abort()
            if state == "published":
                self.assertTrue((draft.root / sha256(b"x").hexdigest()).exists())
