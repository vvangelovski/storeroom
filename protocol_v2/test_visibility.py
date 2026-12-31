"""Portable stdlib suite. Native core evidence runs only beside a source checkout."""

import json
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .generate import export
from .local import Blocked, Fixture, receipt
from .verify import evaluate, verify

ROOT = Path(__file__).resolve().parents[1]
RAW = Path(__file__).with_name("export.json").read_bytes()


class Corpus(unittest.TestCase):
    def test_exact(self) -> None:
        self.assertEqual(export(), RAW)
        result = verify(RAW)
        self.assertEqual(len(result), 10)
        self.assertEqual([k for k, v in result.items() if not v[0]], ["absent"])
        self.assertEqual([k for k, v in result.items() if v[1] == "active"], ["live"])
        self.assertEqual(verify(json.dumps(json.loads(RAW)[::-1]).encode()), result)

    def test_spoof(self) -> None:
        rows = json.loads(RAW)
        attacks = [rows[:-1], rows[:-1] + rows[:1]]
        for name, change in [
            ("undone", {"current": "active"}),
            ("removed", {"historical": False}),
            ("rollback", {"tip": 1, "current": "active"}),
            ("live", {"tip": True}),
            ("gap", {"extra": 1}),
            ("foreign", {"receipt": receipt() | {"revision": True}}),
            ("live", {"receipt": receipt() | {"tenant": "west"}}),
        ]:
            attacks.append([r | change if r["case"] == name else r for r in rows])
        # Suppress the compensation and rewrite all dependent fields.
        attacks.append([rows[0], rows[0] | {"case": "undone"}, *rows[2:]])
        for attack in attacks:
            with self.assertRaises(ValueError):
                verify(json.dumps(attack).encode())
        for raw in [
            RAW.replace(b'"seq": 1', b'"seq": true', 1),
            RAW.replace(b'"pin":', rb'"p\u0069n":"x","pin":', 1),
            RAW.replace(b'"tip": 1', b'"tip": NaN', 1),
            RAW + b" " * 65536,
        ]:
            with self.assertRaises(ValueError):
                verify(raw)

    def test_order(self) -> None:
        r = receipt()
        a, b = json.loads(RAW)[1]["history"]
        for history in [[a, a], [a, b, b], [a, b, a], [a, b | {"seq": True}]]:
            self.assertEqual(evaluate(r, history, None, None), (True, "conflict"))
        self.assertEqual(evaluate(r, [b, a], 2, "alpha"), (False, "conflict"))
        self.assertEqual(evaluate(r, [a, b], 1, None), (True, "conflict"))
        self.assertEqual(evaluate(r, [a, b], None, None), (True, "unknown"))


class Boundary(unittest.TestCase):
    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.f = Fixture(self.root, create=True)
        self.addCleanup(self.f.close)

    def reopen(self) -> Fixture:
        other = Fixture(self.root)
        self.addCleanup(other.close)
        return other

    def test_replay_and_restored_bytes(self) -> None:
        f = self.f
        self.assertEqual(f.retry(receipt(), b"alpha"), receipt())
        self.assertEqual(f.compensate(), "appended")
        with f.a:
            f.a.execute("DELETE FROM payload")
        for _ in range(2):
            other = self.reopen()
            self.assertEqual(other.retry(receipt(), b"alpha"), receipt())
            self.assertEqual(other.compensate(), "replay")
            self.assertEqual(other.status(), "reversed")
            self.assertFalse(other.a.execute("SELECT * FROM payload").fetchall())
            self.assertEqual(len(other.history()), 2)
        with f.a:
            f.a.execute("INSERT INTO payload VALUES(1,?)", (b"alpha",))
        self.assertEqual(f.status(), "reversed")
        with self.assertRaises(Blocked):
            f.read()
        with self.assertRaises(Blocked):
            f.retry(receipt(), b"beta")
        with self.assertRaises(Blocked):
            f.retry(receipt() | {"revision": True}, b"alpha")

    def test_lost_or_replaced_live_payload(self) -> None:
        f = self.f
        for sql in ("UPDATE payload SET data=x'414C504841'", "DELETE FROM payload"):
            with f.a:
                f.a.execute(sql)
            with self.assertRaises(Blocked):
                self.reopen().read()
            with self.assertRaises(Blocked):
                f.retry(receipt(), b"alpha")
            self.assertEqual(len(f.history()), 1)
        self.assertIsNone(f.a.execute("SELECT data FROM payload").fetchone())

    def test_omission(self) -> None:
        f = self.f
        f.compensate()
        with f.h:
            f.h.execute("DELETE FROM log WHERE seq=2")
        self.assertEqual(
            evaluate(receipt(), f.history(), f.state()[0], "alpha"), (True, "unknown")
        )
        # A stale tip supplied with the rollback would fool the projection.
        self.assertEqual(evaluate(receipt(), f.history(), 1, "alpha"), (True, "active"))
        for _ in range(2):
            other = self.reopen()
            with self.assertRaises(Blocked):
                other.read()
            with self.assertRaises(Blocked):
                other.compensate()
            with self.assertRaises(Blocked):
                other.retry(receipt(), b"alpha")
        self.assertEqual(len(f.history()), 1)

    def test_fork(self) -> None:
        f = self.f
        fork = receipt() | {"op": "forged"}
        with f.h:
            f.h.execute(
                "UPDATE log SET entry=?",
                (json.dumps(dict(seq=1, kind="settle", receipt=fork)),),
            )
        self.assertEqual(
            evaluate(fork, f.history(), f.state()[0], "alpha"), (True, "active")
        )
        with self.assertRaises(Blocked):
            self.reopen().read()

    def test_use_gap(self) -> None:
        observed = self.f.status()
        self.reopen().compensate()
        self.assertEqual(observed, "active")
        self.assertEqual(
            self.f.a.execute("SELECT data FROM payload").fetchone(), (b"alpha",)
        )
        with self.assertRaises(Blocked):
            self.f.read()

    def test_interrupted(self) -> None:
        with (
            patch.object(self.f, "_finish", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.f.compensate()
        with self.assertRaises(Blocked):
            self.reopen().read()
        with self.assertRaises(Blocked):
            self.f.retry(receipt(), b"alpha")

    def test_race(self) -> None:
        # Two parent pipe readers only. All effect work runs in the children.
        cmd = [sys.executable, "-S", "-m", "protocol_v2.contender", str(self.root)]
        results = []
        children = []
        try:
            for _ in range(2):
                children.append(
                    subprocess.Popen(
                        cmd,
                        cwd=ROOT,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        text=True,
                    )
                )
            pool = ThreadPoolExecutor(2)
            try:
                ready = []
                for p in children:
                    assert p.stdout
                    ready.append(pool.submit(p.stdout.readline))
                for line in ready:
                    self.assertEqual(line.result(timeout=5), "active\n")
                for p in children:
                    assert p.stdin
                    p.stdin.write("go\n")
                    p.stdin.flush()
                for p in children:
                    results.append(p.communicate(timeout=6)[0].strip())
                    self.assertEqual(p.returncode, 0)
            finally:
                pool.shutdown(wait=False)
        finally:
            for p in children:
                if p.stdin and not p.stdin.closed:
                    p.stdin.close()
                p.wait(timeout=5)
        self.assertEqual(results.count("appended"), 1)
        self.assertIn(
            next(x for x in results if x != "appended"), ("blocked", "replay")
        )
        self.assertEqual(self.reopen().status(), "reversed")
        self.assertEqual(len(self.f.history()), 2)

    @unittest.skipUnless(
        (ROOT / "storeroom/core/__init__.py").is_file(), "native core absent"
    )
    def test_native_pin(self) -> None:
        core = import_module("storeroom.core")
        self.assertEqual(
            Path(core.__file__ or "").resolve(), ROOT / "storeroom/core/__init__.py"
        )
        doc, n = core.Document("east", "case-7").publish(
            b"alpha", request="r1", expected=0
        )
        self.assertEqual(doc.read(n), self.f.read())
        self.f.compensate()
        copy, m = doc.restore(n, expected=1, request="restore")
        self.assertEqual(copy.read(m), b"alpha")
        self.assertEqual(self.f.status(), "reversed")
        with self.assertRaises(Blocked):
            self.f.read()
