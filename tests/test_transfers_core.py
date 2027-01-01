import unittest
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from storeroom.core import Conflict, Unverified
from storeroom.core.repository import LocalRepository
from storeroom.core.transfers import Grant, QuotaExceeded, Transfers, Upload


def draft(data: bytes = b"rain") -> Upload:
    return Upload("farm", "log", "entry", 0, len(data), sha256(data).hexdigest())


class TransferTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.repo = LocalRepository.create(root / "store")
        self.path = root / "sessions"
        self.now = 5
        self.service = Transfers(
            self.repo, self.path, quota=4, sessions=2, clock=lambda: self.now
        )
        self.writer = Grant("farm", "log", "upload", 10)
        self.reader = replace(self.writer, action="read")
        self.send = self.service.exchange

    def stage(self, data: bytes = b"rain") -> None:
        self.send(self.writer, draft(), "resume")
        self.send(self.writer, draft(), "append", block=data)

    def test_contract(self) -> None:
        with self.assertRaises(ValueError):
            replace(draft(), expected=True)
        with self.assertRaises(LookupError):
            self.send(self.writer, draft(), "finish")
        self.assertEqual(self.send(self.writer, draft(), "resume"), {"offset": 0})
        with self.assertRaises(ValueError):
            self.send(self.writer, draft(), "append", block=b"rains")

    def test_resume(self) -> None:
        self.stage(b"ra")
        reopened = Transfers(self.repo, self.path, quota=4, clock=lambda: 6)
        self.assertEqual(
            reopened.exchange(self.writer, draft(), "resume"), {"offset": 2}
        )
        with self.assertRaises(Conflict):
            self.send(self.writer, draft(), "append", block=b"in")
        reopened.exchange(self.writer, draft(), "append", offset=2, block=b"in")
        self.assertEqual(
            self.send(self.writer, draft(), "finish"), {"offset": 4, "revision": 1}
        )

    def test_lost_commit(self) -> None:
        self.stage()
        publish = self.repo.publish

        def lose(*args: object, **kwargs: object) -> None:
            publish("farm", "log", b"rain", request="entry", expected=0)
            raise ConnectionError

        with (
            patch.object(self.repo, "publish", side_effect=lose),
            self.assertRaises(ConnectionError),
        ):
            self.send(self.writer, draft(), "finish")
        for op in ("finish", "resume"):
            result = self.send(
                self.writer, draft(), "finish" if op == "finish" else "resume"
            )
            self.assertEqual(result["revision"], 1)
        self.assertEqual(self.repo.load("farm", "log").head, 1)

    def test_conflict(self) -> None:
        self.stage()
        self.repo.publish("farm", "log", b"sun", request="other", expected=0)
        with self.assertRaises(Conflict):
            self.send(self.writer, draft(), "finish")
        with self.assertRaises(Conflict):
            self.send(self.writer, replace(draft(), expected=1), "resume")
        self.assertEqual(self.repo.load("farm", "log").read(1), b"sun")

    def test_corruption(self) -> None:
        self.stage(b"snow")
        with self.assertRaises(Unverified):
            self.send(self.writer, draft(), "finish")
        self.assertEqual(self.repo.load("farm", "log").head, 0)

    def test_preview(self) -> None:
        for i, data in enumerate((b"\xff", b"bad\0", b"x" * 4097, "\u202e".encode())):
            self.repo.publish("farm", "log", data, request=str(i), expected=i)
            with self.assertRaises(ValueError):
                self.service.preview(self.reader, "farm", "log", i + 1)

    def test_compare(self) -> None:
        for i, data in enumerate((b"rain", b"rain\n")):
            self.repo.publish("farm", "log", data, request=str(i), expected=i)
        self.assertTrue(
            self.service.compare(self.reader, "farm", "log", 1, 2).endswith("\n+")
        )
        self.assertEqual(self.service.compare(self.reader, "farm", "log", 1, 1), "")
        with self.assertRaises(LookupError):
            self.service.compare(self.reader, "farm", "log", 1, 3)

    def test_scope(self) -> None:
        for grant in (
            self.reader,
            replace(self.writer, key="other"),
            replace(self.writer, tenant="other"),
        ):
            with self.assertRaises(PermissionError):
                self.send(grant, draft(), "resume")
        with self.assertRaises(PermissionError):
            self.service.preview(self.writer, "farm", "log", 1)

    def test_expiry(self) -> None:
        self.stage()
        self.now = 10
        with self.assertRaises(PermissionError):
            self.send(self.writer, draft(), "finish")
        with self.assertRaises(PermissionError):
            self.send(self.writer, draft(), "discard")
        self.assertEqual(self.repo.load("farm", "log").head, 0)

    def test_reservations(self) -> None:
        self.stage(b"r")
        next_upload = replace(draft(), key="next")
        grant = replace(self.writer, key="next")
        with self.assertRaises(QuotaExceeded):
            self.send(grant, next_upload, "resume")
        self.send(self.writer, draft(), "discard")
        self.send(grant, next_upload, "resume")
        self.send(
            replace(grant, tenant="other"),
            replace(next_upload, tenant="other"),
            "resume",
        )

    def test_empty_slots(self) -> None:
        for token in ("one", "two"):
            self.send(self.writer, replace(draft(b""), request=token), "resume")
        with self.assertRaises(QuotaExceeded):
            self.send(self.writer, draft(), "resume")
        self.send(self.writer, replace(draft(b""), request="one"), "finish")
        self.send(self.writer, draft(), "resume")
