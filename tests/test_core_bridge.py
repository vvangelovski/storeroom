"""Small Django checks against literal expectations shared with the value API."""

import subprocess
import sys
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import Any
from unittest.mock import patch

from django.db import transaction
from django.test import TransactionTestCase

from storeroom import api, core, workers
from storeroom import documents as d
from storeroom.models import Document, Revision, Upload


def allow(*args: object) -> bool:
    return True


class Bridge(TransactionTestCase):
    def test_unconfigured(self) -> None:
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                """
import sys
sys.path.insert(0,sys.argv[1])
from django.conf import settings
assert not settings.configured
from storeroom import core
assert core.Document('t','k').head == 0
assert not settings.configured and 'storeroom.models' not in sys.modules
""",
                str(Path(__file__).resolve().parents[1]),
            ],
            check=True,
            timeout=8,
        )

    def test_metadata(self) -> None:
        good: dict[str, Any] = dict(
            tenant="t",
            key="a",
            request="r",
            expected=0,
            size=0,
            digest=sha256(b"").hexdigest(),
        )
        for field, value, error in [
            ("key", " ", "identifier"),
            ("storage", "x\0", "identifier"),
            ("request", "x" * 129, "identifier"),
            ("expected", True, "upload metadata"),
            ("size", -1, "upload metadata"),
            ("digest", None, "upload metadata"),
            ("digest", "F" * 64, "upload metadata"),
            ("filename", "..", "revision metadata"),
            ("filename", "a/b", "revision metadata"),
            ("author", "a\n", "revision metadata"),
            ("content_type", "a/b;c", "revision metadata"),
        ]:
            invalid = good.copy()
            invalid[field] = value
            for check in (core.validate_upload, d.reserve):
                with (
                    self.subTest(field=field, value=value, check=check),
                    self.assertRaisesRegex(ValueError, "^Invalid " + error + "$"),
                ):
                    check(**invalid)
        self.assertFalse(Document.objects.exists())
        with transaction.atomic(), self.assertRaises(RuntimeError):
            d.reserve(**(good | {"expected": True}))
        with patch.object(
            core, "validate_upload", wraps=core.validate_upload
        ) as validate:
            row = d.reserve(**good)
            validate.assert_called_once()
        self.assertEqual(row.state, "reserved")
        self.assertIs(workers.publication_key, core.publication_key)

    def test_revision_parity(self) -> None:
        value = core.Document("t", "a")
        for expected, data in enumerate((b"AA", b"A")):
            request = str(expected)
            value, n = value.publish(data, expected=expected, request=request)
            result = api.publish(
                "t",
                "a",
                BytesIO(data),
                expected=expected,
                request=request,
                authorize=allow,
            )
            self.assertEqual(result.number, n)
        first = Revision.objects.get(number=1)
        value, n = value.restore(1, expected=2, request="recover")
        restored = api.restore(first, expected=2, request="recover", authorize=allow)
        self.assertEqual(restored.number, n)
        self.assertEqual(
            api.restore(first, expected=2, request="recover", authorize=allow), restored
        )
        with self.assertRaises(d.Conflict):
            api.restore(restored, expected=2, request="recover", authorize=allow)
        with self.assertRaises(core.Conflict):
            value.restore(3, expected=2, request="recover")
        with self.assertRaises(PermissionError):
            api.publish(
                "t",
                "a",
                BytesIO(b"AA"),
                expected=0,
                request="0",
                authorize=lambda *_: False,
            )
        with self.assertRaises(Revision.DoesNotExist):
            d.read_bytes("other", "a", 1)
        self.assertEqual(
            list(value.history()),
            list(Document.objects.get().history().values_list("number", flat=True)),
        )
        for number in value.history():
            self.assertEqual(value.read(number), d.read_bytes("t", "a", number))
        with (
            patch.object(core, "matches_content", return_value=False),
            self.assertRaises(d.Unverified),
        ):
            d.read_bytes("t", "a", 1)

    def test_rollback(self) -> None:
        def publish() -> Any:
            return api.publish(
                "t", "a", BytesIO(b"x"), request="r", expected=0, authorize=allow
            )

        with (
            patch.object(Revision.objects, "create", side_effect=RuntimeError("cut")),
            self.assertRaisesRegex(RuntimeError, "cut"),
        ):
            publish()
        self.assertEqual(Document.objects.get().head, 0)
        self.assertEqual(Upload.objects.get().state, "stored")
        self.assertEqual(publish().number, 1)
        self.assertEqual(publish().number, 1)
        self.assertEqual(Revision.objects.count(), 1)
