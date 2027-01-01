"""Independent SQLite and filesystem expectations for the checkout lab."""

import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TransactionTestCase

from examples.check_import import compare
from examples.contracts.models import Contract
from storeroom import documents
from storeroom.models import Document, Upload


class Lab(SimpleTestCase):
    def test_restart(self):
        with TemporaryDirectory() as work:
            root = Path(work) / "lab"

            def invoke(action, code=0):
                result = subprocess.run(
                    [sys.executable, "-m", "examples.adoption", root, action],
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                self.assertEqual(result.returncode, code, result.stderr)
                if code:
                    self.assertIn("Injected interruption", result.stderr)
                return result.stdout

            invoke("init")

            def snapshot():
                return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}

            original = snapshot()
            preview = invoke("preview")
            self.assertEqual(snapshot(), original)
            before = root / "before"
            before.write_text(preview)
            invoke("interrupt", 1)
            media = root / "private"
            self.assertEqual(len(list((media / "storeroom").iterdir())), 1)
            legacy = "north lot 31\nnorth lot 42\nsouth lot 31\n"
            self.assertEqual(invoke("legacy"), legacy)
            applied = invoke("apply")
            self.assertEqual(invoke("apply"), applied)
            self.assertEqual(invoke("verify"), applied)
            after = root / "after"
            after.write_text(applied)
            self.assertEqual(compare(before, after), 3)
            lines = applied.splitlines(keepends=True)
            for bad in (
                lines[:-1],
                lines + lines[:1],
                [],
                [applied.replace("north", "south")],
            ):
                after.write_text("".join(bad))
                with self.assertRaises(ValueError):
                    compare(before, after)
            self.assertEqual(invoke("attachment"), "north delivery:17 verified 1\n")
            self.assertEqual(invoke("attachment"), "north delivery:17 verified 1\n")
            self.assertEqual(invoke("legacy"), legacy)
            expected = {
                ("north", "contracts.contract:legacy:1"): b"north lot 31\n",
                ("north", "contracts.contract:legacy:2"): b"north lot 42\n",
                ("south", "contracts.contract:legacy:3"): b"south lot 31\n",
                ("north", "delivery:17"): b"17 crates received\n",
            }
            for line in lines:
                row = json.loads(line)
                data = expected[row["tenant"], row["key"]]
                self.assertEqual(row["digest"], sha256(data).hexdigest())
                self.assertEqual(row["size"], len(data))
            with closing(sqlite3.connect(root / "lab.sqlite3")) as db:
                rows = db.execute("""SELECT d.tenant,d.key,d.head,r.number,u.name,u.digest,u.state
                FROM storeroom_revision r JOIN storeroom_document d ON d.id=r.document_id
                JOIN storeroom_upload u ON u.id=r.upload_id AND u.document_id=d.id""").fetchall()
                self.assertEqual(
                    db.execute("SELECT COUNT(*) FROM storeroom_upload").fetchone(), (4,)
                )
                self.assertEqual(
                    db.execute(
                        "SELECT id,tenant,legacy,agreement_id FROM contracts_contract ORDER BY id"
                    ).fetchall(),
                    [
                        (1, "north", "north/31/order.txt", 1),
                        (2, "north", "north/42/order.txt", 2),
                        (3, "south", "south/31/order.txt", 3),
                    ],
                )
            for tenant, key, head, number, name, digest, state in rows:
                data = expected.pop((tenant, key))
                self.assertEqual((head, number, state), (1, 1, "published"))
                self.assertEqual((media / name).read_bytes(), data)
                self.assertEqual(digest, sha256(data).hexdigest())
            self.assertFalse(expected)
            for path, data in original.items():
                if path.name != "lab.sqlite3":
                    self.assertEqual(path.read_bytes(), data)


class Migration(TransactionTestCase):
    def setUp(self):
        self.enterContext(
            self.settings(
                MEDIA_ROOT=self.enterContext(TemporaryDirectory()),
                STORAGES={
                    "default": {
                        "BACKEND": "django.core.files.storage.FileSystemStorage"
                    }
                },
            )
        )
        doc = Document.objects.create(tenant="north", key="original")
        self.obj = Contract.objects.create(tenant="north", agreement=doc)
        self.obj.legacy.save("invoice.txt", ContentFile(b"one"))
        self.path = Path(self.obj.legacy.path)

    def invoke(self, **kwargs):
        out = StringIO()
        call_command(
            "storeroom_import",
            "contracts.Contract",
            "legacy",
            tenant="north",
            stdout=out,
            **kwargs,
        )
        return json.loads(out.getvalue())

    def test_collision_and_drift(self):
        key = self.invoke()["key"]
        Document.objects.create(tenant="south", key=key, head=7)
        with self.assertRaises(CommandError):
            self.invoke(verify=True)
        self.invoke(apply=True)
        self.path.write_bytes(b"two")
        for options in (dict(apply=True), dict(verify=True)):
            with self.assertRaises(CommandError):
                self.invoke(**options)
        self.assertEqual(Document.objects.get(tenant="south").head, 7)
        self.assertEqual(Upload.objects.count(), 1)
        self.path.write_bytes(b"one")
        self.invoke(verify=True)
        row = Upload.objects.get()
        with self.obj.legacy.storage.open(row.name, "wb") as stream:
            stream.write(b"bad")
        with self.assertRaises(CommandError):
            self.invoke(verify=True)
        self.assertEqual(self.path.read_bytes(), b"one")

    def test_missing_and_changed_between_reads(self):
        with patch("storeroom.api.import_file", side_effect=self.swap):
            with self.assertRaises(CommandError):
                self.invoke(apply=True)
        self.assertFalse(Upload.objects.exists())
        self.path.unlink()
        with self.assertRaises(CommandError):
            self.invoke()

    def swap(self, file, **kwargs):
        from storeroom.api import publish

        kwargs.pop("apply")
        return publish(source=ContentFile(b"two"), filename=file.name, **kwargs)

    def test_attachment_refusal(self):
        from types import SimpleNamespace

        for deleted, complete in [(True, True), (False, False)]:
            with self.assertRaises(ValueError):
                documents.import_attachment(
                    "north",
                    None,
                    SimpleNamespace(is_deleted=deleted, is_upload_completed=complete),
                )

    def test_hidden_and_empty(self):
        with patch.object(
            Contract._default_manager,
            "filter",
            return_value=Contract._base_manager.none(),
        ):
            with self.assertRaisesMessage(CommandError, "hides tenant rows"):
                self.invoke(apply=True)
        Contract.objects.create(tenant="north", agreement=self.obj.agreement)
        self.assertEqual(self.invoke()["size"], 3)
        self.assertFalse(Upload.objects.exists())

    def test_existing_head(self):
        key = self.invoke()["key"]
        doc = Document.objects.create(tenant="north", key=key)
        doc.publish(
            ContentFile(b"one"),
            request="unrelated",
            expected=0,
            authorize=lambda *_: True,
        )
        for kwargs in (dict(apply=True), dict(verify=True)):
            with self.assertRaises(CommandError):
                self.invoke(**kwargs)
        self.assertEqual(Upload.objects.get().request, "unrelated")
