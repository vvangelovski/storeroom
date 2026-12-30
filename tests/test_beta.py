from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.files.base import ContentFile
from django.test import TransactionTestCase

from storeroom import documents as d
from storeroom import maintenance, multipart
from storeroom.models import Revision

from .test_documents import publish, reserve


def allow(*args):
    return True


class Beta(TransactionTestCase):
    def test_disk(self):
        row = reserve()
        key = ("shop", row.pk)
        with (
            TemporaryDirectory() as root,
            self.settings(
                STOREROOM_STAGE="local",
                STOREROOM_STAGES={"local": ("storeroom.stage.Directory", root)},
            ),
        ):
            for expected in [True, False]:
                self.assertEqual(
                    multipart.put(
                        *key, 0, b"signed", digest=row.digest, authorize=allow
                    ),
                    expected,
                )
            (path,) = Path(root).iterdir()
            path.write_bytes(b"forged")
            with self.assertRaises(d.Unverified):
                multipart.assemble(*key, authorize=allow)
            path.write_bytes(b"signed")
            multipart.assemble(*key, authorize=allow)
            publish(row)
            maintenance.collect(*key, age=timedelta(), apply=True)
            self.assertFalse(path.exists())

    def test_batch(self):
        a = reserve()
        b = d.reserve(
            tenant="shop",
            key="other",
            request="b",
            digest=sha256(b"signed").hexdigest(),
            size=6,
            expected=0,
        )
        keys = [b.pk, a.pk]
        for pk in keys:
            d.write("shop", pk, ContentFile(b"signed"))
        with self.assertRaises(PermissionError):
            d.finalize_many("shop", keys, authorize=lambda doc, row: row.pk != b.pk)
        self.assertFalse(Revision.objects.exists())
        for _ in range(2):
            self.assertEqual(
                [r.upload_id for r in d.finalize_many("shop", keys, authorize=allow)],
                keys,
            )
