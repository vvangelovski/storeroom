from hashlib import sha256
from io import BytesIO
from tempfile import TemporaryFile
from types import SimpleNamespace
from unittest.mock import patch

from django.core.files import File
from django.test import TransactionTestCase

from storeroom import documents as d
from storeroom import multipart as m

from .test_documents import reserve


class Bounds(TransactionTestCase):
    def test_invalid_count(self):
        class Broken(BytesIO):
            def readinto(self, buffer):
                return next(self.counts)

        for count in (None, -1, 262145):
            size = 262143 if count == -1 else 262144
            stream = Broken()
            stream.counts = iter((count, 0))
            row = SimpleNamespace(size=size, digest=sha256(bytes(size)).hexdigest())
            with (
                patch.object(d, "object_source", return_value=File(stream)),
                self.assertRaises(d.Unverified),
            ):
                d._verify(row)
            self.assertTrue(stream.closed)

    def test_read_sizes(self):
        for size in (0, 1, 64, 262145):
            data = b"x" * size
            row = SimpleNamespace(size=size, digest=sha256(data).hexdigest())
            for extra in (b"", b"!"):
                stream = BytesIO(data + extra)
                with (
                    patch.object(stream, "readinto", wraps=stream.readinto) as read,
                    patch.object(d, "object_source", return_value=stream),
                ):
                    if extra:
                        with self.assertRaises(d.Unverified):
                            d._verify(row)
                    else:
                        d._verify(row)
                    self.assertLessEqual(
                        max(len(call.args[0]) for call in read.call_args_list),
                        min(size + 1, 262144),
                    )
                self.assertTrue(stream.closed)

    def test_cancel_before_claim(self):
        row = reserve()
        args = ("shop", row.pk)
        m.put(*args, 0, b"signed", digest=row.digest, authorize=lambda *_: True)
        tmp = TemporaryFile()

        def cancel(*unused):
            d.cancel(*args)
            return True

        with (
            patch.object(m, "TemporaryFile", return_value=tmp),
            patch.object(d, "_store") as store,
            self.assertRaises(d.Conflict),
        ):
            m.assemble(*args, authorize=cancel)
        self.assertTrue(tmp.closed)
        store.assert_not_called()
        row.refresh_from_db()
        self.assertEqual(row.state, "cancelled")
        self.assertFalse(d.Revision.objects.exists())

    def test_short_reads(self):
        class Short(BytesIO):
            def readinto(self, buffer):
                return super().readinto(buffer[:3])

        data = b"short reads"
        row = SimpleNamespace(size=len(data), digest=sha256(data).hexdigest())
        for payload in (data, data[:-1], data + b"!"):
            source = Short(payload)
            out = BytesIO()
            with patch.object(d, "object_source", return_value=File(source)):
                if payload == data:
                    d._verify(row, out)
                    self.assertEqual(out.getvalue(), data)
                else:
                    with self.assertRaises(d.Unverified):
                        d._verify(row, out)
            self.assertTrue(source.closed)

    def test_denied_claim(self):
        row = reserve()
        args = ("shop", row.pk)
        m.put(*args, 0, b"signed", digest=row.digest, authorize=lambda *_: True)
        decisions = iter((True, False))
        with patch.object(d, "_store") as store, self.assertRaises(PermissionError):
            m.assemble(*args, authorize=lambda *_: next(decisions))
        store.assert_not_called()
        row.refresh_from_db()
        self.assertEqual(row.state, "staging")
