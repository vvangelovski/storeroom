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
                [
                    r.upload_id
                    for r in d.finalize_many(
                        "shop", (key.hex for key in keys), authorize=allow
                    )
                ],
                keys,
            )

    def test_move(self):
        from storeroom import lifecycle, moves

        row = reserve()
        d.write("shop", row.pk, ContentFile(b"signed"))
        publish(row)
        lifecycle.hold("shop", row.pk, "audit", "a")
        step = moves.prepare("shop", row.pk, "job", "backup")
        self.assertEqual(moves.advance("shop", step.pk, inspect=True), "planned")
        for _ in range(2):
            self.assertEqual(moves.advance("shop", step.pk), "moved")
        self.assertEqual(moves.advance("shop", step.pk, inspect=True), "moved")
        self.assertEqual(moves.advance("shop", step.pk, rollback=True), "reverted")
        with self.assertRaises(d.Conflict):
            lifecycle.withdraw("shop", row.pk, "a", apply=True)
        self.assertEqual(d.read_bytes("shop", "agreement", 1), b"signed")

    def test_contract(self):
        from io import BytesIO
        from unittest.mock import Mock

        from storeroom import versions

        for provider in [versions.Azure, versions.GCS]:
            storage = Mock(gzip=False)
            storage._normalize_name.side_effect = lambda n: n
            storage._get_valid_path.side_effect = lambda n: n
            blob = storage.bucket.get_blob.return_value = (
                storage.client.get_blob_client.return_value
            )
            blob.generation = 4
            blob.get_blob_properties.return_value.version_id = "4"
            blob.open.return_value = blob.download_blob.return_value = BytesIO(b"ok")
            try:
                with self.settings(
                    STOREROOM_PROVIDERS={
                        "default": lambda _, p=provider, s=storage: p(s)
                    }
                ):
                    self.assertEqual(versions.validate("default"), {"latest", "read"})
                    with self.assertRaises(versions.Unsupported):
                        versions.feature("default", "protect")
                adapter = provider(storage)
                self.assertEqual(adapter.latest("x"), "4")
                with adapter.read("x", "4") as source:
                    self.assertEqual(source.read(2), b"ok")
            except ModuleNotFoundError as e:
                if e.name != "azure":
                    raise
                continue
            if provider is versions.Azure:
                storage.client.get_blob_client.assert_called_with("x", version_id="4")
            else:
                storage.bucket.get_blob.assert_called_with("x", generation=4)

    def test_batch_quarantine(self):
        row = reserve()
        d.write("shop", row.pk, ContentFile(b"signed"))
        with self.assertRaises(d.Conflict):
            d.finalize_many("shop", [row.pk, row.pk], authorize=allow)
        with (
            self.settings(STOREROOM_SCANNER=lambda _: False),
            self.assertRaises(d.Unverified),
        ):
            d.finalize_many("shop", [row.pk.hex], authorize=allow)
        row.refresh_from_db()
        self.assertEqual(row.state, "quarantined")

    def test_interrupted_stage(self):
        from unittest.mock import patch

        from storeroom.stage import orphans

        row = reserve()
        key = "shop", row.pk
        with (
            TemporaryDirectory() as root,
            self.settings(
                STOREROOM_STAGE="local",
                STOREROOM_STAGES={"local": ("storeroom.stage.Directory", root)},
            ),
        ):
            with (
                patch(
                    "storeroom.multipart.Part.objects.create", side_effect=TimeoutError
                ),
                self.assertRaises(TimeoutError),
            ):
                multipart.put(*key, 0, b"signed", digest=row.digest, authorize=allow)
            self.assertEqual(multipart.status(*key, authorize=allow)["received"], [])
            (orphan,) = orphans("local")
            multipart.put(*key, 0, b"signed", digest=row.digest, authorize=allow)
            self.assertEqual(list(orphans("local")), [orphan])
            for path in Path(root).iterdir():
                if path.name != orphan:
                    path.write_bytes(b"short")
            with self.assertRaises(d.Unverified):
                multipart.assemble(*key, authorize=allow)
