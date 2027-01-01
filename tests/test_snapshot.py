"""Small independent negative controls for the checkout verifier."""

import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import UUID

from ci.check_snapshot import verify


class Snapshot(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.token = UUID(int=1).hex
        self.path = self.root / "media" / "storeroom" / self.token
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b"ice")
        with closing(sqlite3.connect(self.root / "db")) as sql, sql:
            sql.executescript("""
                create table storeroom_document(id,tenant,key,head);
                insert into storeroom_document values(1,'lab','log',1);
                create table storeroom_upload(id,document_id,name,size,digest,request,
                    expected,state,withdrawn,storage,version,pending_name);
                create table storeroom_revision(id,document_id,number,upload_id);
                create table storeroom_event(revision_id);
                insert into storeroom_event values(1);
            """)
            sql.execute(
                """insert into storeroom_upload values
                (?,1,?,3,?,'1',0,'published',null,'default','','')""",
                (self.token, "storeroom/" + self.token, sha256(b"ice").hexdigest()),
            )
            sql.execute("insert into storeroom_revision values(1,1,1,?)", (self.token,))
        self.assertEqual(self.inspect(), [self.token])

    def inspect(self):
        return verify(self.root, "lab", [b"ice"])

    def test_inventory(self):
        for extra in ("db-wal", "media/extra", "media/storeroom/orphan"):
            path = self.root / extra
            path.touch()
            with self.assertRaises(ValueError):
                self.inspect()
            path.unlink()

    def test_ledger(self):
        with closing(sqlite3.connect(self.root / "db")) as sql, sql:
            sql.execute("update storeroom_upload set digest='wrong'")
        with self.assertRaisesRegex(ValueError, "wrong publication"):
            self.inspect()

    def test_missing_event(self):
        with closing(sqlite3.connect(self.root / "db")) as sql, sql:
            sql.execute("delete from storeroom_event")
        with self.assertRaisesRegex(ValueError, "wrong inventory"):
            self.inspect()

    def test_link(self):
        self.path.unlink()
        self.path.symlink_to(self.root / "db")
        with self.assertRaisesRegex(ValueError, "wrong content"):
            self.inspect()
