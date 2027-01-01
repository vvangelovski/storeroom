"""Fresh interpreter for every command, inspect the saved fixtures independently."""

import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase


class Apps(TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))

    def invoke(self, action, code=0):
        result = subprocess.run(
            [
                sys.executable,
                *self.flags,
                "-m",
                "examples." + self.module,
                self.base,
                action,
            ],
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, code, result.stderr)
        return (result.stderr if code == 1 else result.stdout).strip()

    flags = ()

    def query(self, sql):
        with closing(
            sqlite3.connect((self.root / "db").as_uri() + "?mode=ro", uri=True)
        ) as db:
            return db.execute(sql).fetchall()

    def media(self):
        return {
            p.name: p.read_bytes() for p in (self.root / "media/storeroom").iterdir()
        }

    def test_contract(self):
        self.module = "contract_desk"
        self.root = self.base / "contracts"
        self.invoke("init")
        self.invoke("crash", 73)
        self.assertEqual(
            self.query("select state from storeroom_upload"), [("stored",)]
        )
        self.assertEqual(self.query("select head from storeroom_document"), [(0,)])
        old = self.media()
        signed = b"CT42 | Harbor Freight | net 30 | signed by Lin and Jo"
        self.assertEqual(list(old.values()), [signed])
        for action in ("sign", "sign", "amend", "tamper"):
            self.invoke(action)
        self.assertEqual(self.invoke("viewer", 1), "viewer cannot restore")
        self.assertEqual(self.query("select count(*) from storeroom_upload"), [(2,)])
        for action in ("restore", "restore", "check"):
            self.invoke(action)
        files = self.media()
        self.assertTrue(old.items() <= files.items())
        self.assertCountEqual(
            files.values(),
            [signed, signed, b"CT42 | Harbor Freight | net 60 | pending"],
        )
        self.assertEqual(
            self.query("select count(*) from storeroom_hold where released is null"),
            [(1,)],
        )

    def test_inspection(self):
        self.module = "inspection"
        self.root = self.base / "inspection"
        self.invoke("init")
        self.invoke("interrupt")
        self.assertEqual(self.invoke("cross"), "west denied east status")
        self.assertEqual(
            self.query("select number,length(data) from storeroom_part"), [(0, 4194304)]
        )
        self.invoke("east")
        old = self.media()
        for action in ("west", "east", "check"):
            self.invoke(action)
        files = self.media()
        self.assertTrue(old.items() <= files.items())
        self.assertEqual(len(files), 2)
        for team, value in (("east", 91), ("west", 143)):
            [(path,)] = self.query(
                "select name from storeroom_upload where author='" + team + "'"
            )
            self.assertEqual(
                files[Path(path).name],
                b"P5\n2048 2048\n255\n"
                + (bytes([value]) * 960 + b"\xff" * 128 + bytes([value]) * 960) * 2048,
            )

    def test_archive(self):
        self.module = "experiment_archive"
        self.flags = ("-ES",)
        self.invoke("record")
        self.invoke("record")

        def read(name):
            return {
                p.name: p.read_bytes() for p in (self.base / name / "files").iterdir()
            }

        old = read("cold17")
        self.assertIn(b"mean=4 C", old.values())
        self.assertIn(b"minute,celsius\n0,3\n5,5\n10,4\n", old.values())
        self.assertEqual(self.invoke("damage"), "damaged probe refused")
        self.invoke("restore")
        self.invoke("restore")
        self.assertEqual(self.invoke("replay"), "cold17 mean=4 C | provenance matched")
        for name in ("cold17", "backup", "restored"):
            self.assertEqual(read(name), old)
        self.assertNotEqual(read("damaged"), old)
