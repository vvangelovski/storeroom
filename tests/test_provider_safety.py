"""Offline behavior checks for contradictory provider responses and replay."""

import sys
from datetime import timedelta
from io import BytesIO
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import UUID

from django.test import TransactionTestCase

from storeroom import documents as d
from storeroom import lifecycle as life
from storeroom import maintenance as ops
from storeroom import multipart, versions, workers
from storeroom.models import Part, Upload

from .test_documents import publish, reserve


def allow(*args):
    return True


class IsolatedStorage(TransactionTestCase):
    def setUp(self):
        super().setUp()
        root = self.enterContext(TemporaryDirectory())
        self.enterContext(
            self.settings(
                STORAGES={
                    alias: {
                        "BACKEND": "django.core.files.storage.FileSystemStorage",
                        "OPTIONS": {"location": f"{root}/{alias}"},
                    }
                    for alias in ("default", "backup")
                }
            )
        )
        self.enterContext(
            patch.object(Upload._meta.pk, "get_default", return_value=UUID(int=1))
        )
        self.enterContext(
            patch.object(life, "uuid4", side_effect=[UUID(int=2), UUID(int=3)])
        )


class ProviderSafety(IsolatedStorage):
    def setUp(self):
        super().setUp()
        self.row = reserve()
        self.key = ("shop", self.row.pk)
        self.enterContext(
            patch.dict(
                sys.modules,
                {
                    "storages.utils": SimpleNamespace(clean_name=str),
                    "azure.core.exceptions": SimpleNamespace(
                        ResourceNotFoundError=FileNotFoundError
                    ),
                },
            )
        )
        self.storage = Mock(gzip=False, bucket_name="test")
        self.storage._normalize_name.side_effect = str
        self.storage._get_valid_path.side_effect = str
        self.client = self.storage.connection.meta.client
        self.client.head_object.return_value = {"VersionId": "1"}
        self.client.exceptions.ClientError = LookupError
        self.blob = self.storage.client.get_blob_client.return_value
        self.blob.get_blob_properties.return_value.version_id = "1"
        self.generation = self.storage.bucket.get_blob.return_value
        self.generation.generation = 1
        self.generation.open.side_effect = lambda *a, **kw: BytesIO(b"signed")
        self.identity = "1"

        def download(**kwargs):
            stream = BytesIO(b"signed")
            stream.properties = SimpleNamespace(version_id=self.identity)
            return stream

        self.blob.download_blob.side_effect = download
        self.client.get_object.side_effect = lambda **kw: dict(
            VersionId=self.identity, Body=BytesIO(b"signed")
        )

    def backend(self, adapter):
        self.enterContext(
            self.settings(
                STOREROOM_PROVIDERS={"default": lambda _: adapter(self.storage)}
            )
        )

    def stage(self, adapter):
        self.backend(adapter)
        multipart.put(*self.key, 0, b"signed", digest=self.row.digest, authorize=allow)
        multipart.assemble(*self.key, authorize=allow)
        publish(self.row)
        life.replicate(*self.key, "backup")
        self.assertEqual(ops.collect(*self.key, age=timedelta()), 1)
        self.assertEqual(ops.audit(*self.key)["primary"], "verified")

    def contradict(self, adapter):
        self.stage(adapter)
        self.identity = "2"
        self.generation.generation = 2
        with self.assertRaises(d.Unverified):
            next(workers.reconcile("shop", limit=1, apply=True))
        for apply in (False, True):
            with self.assertRaises(d.Unverified):
                ops.collect(*self.key, age=timedelta(), apply=apply)
        self.assertEqual(Part.objects.get().data, b"signed")
        self.assertEqual(Upload.objects.get().storage, "default")

    def test_s3(self):
        self.contradict(versions.S3)

    def test_gcs(self):
        self.contradict(versions.GCS)
        self.storage.bucket.get_blob.return_value = None
        self.assertEqual(
            next(workers.reconcile("shop", apply=True, limit=1))["action"], "repaired"
        )

    def test_azure(self):
        self.contradict(versions.Azure)

    def test_azure_cleanup(self):
        self.stage(versions.Azure)
        self.identity = "2"
        with self.assertRaises(d.Unverified):
            ops.collect(*self.key, age=timedelta(), apply=True)
        self.assertEqual(Part.objects.get().data, b"signed")

    def test_repair_recheck(self):
        self.stage(versions.S3)
        self.identity = "2"
        with self.assertRaises(d.Unverified):
            ops.repair(*self.key, self.row.replica_set.get().pk, apply=True)
        self.assertEqual(Upload.objects.get().storage, "default")

    def test_azure_mapping(self):
        backend = versions.Azure(self.storage)
        for reported in ("2", None, "1"):
            stream = BytesIO(b"signed")
            stream.properties = {"version_id": reported}
            self.blob.download_blob.side_effect = None
            self.blob.download_blob.return_value = stream
            if reported == "1":
                with backend.read("a", "1") as source:
                    self.assertEqual(source.read(), b"signed")
            else:
                with self.assertRaises(d.VersionMismatch):
                    backend.read("a", "1")
                self.assertTrue(stream.closed)

    def move(self, alias="backup"):
        replica = life.replicate(*self.key, alias)
        life.promote(*self.key, replica.pk, apply=True)
        self.assertNotEqual(Upload.objects.get().name, self.row.name)

    def transfer_providers(self):
        def factory(storage):
            return versions.S3(self.storage)

        self.enterContext(
            self.settings(STOREROOM_PROVIDERS={"default": factory, "backup": factory})
        )

    def test_native_moved(self):
        from storeroom import native

        self.transfer_providers()
        self.client.get_bucket_versioning.return_value = {"Status": "Enabled"}
        self.client.create_multipart_upload.return_value = {"UploadId": "session"}
        self.client.upload_part.return_value = {"ETag": "part"}
        self.client.get_paginator.return_value.paginate.return_value = [
            {"Parts": [{"PartNumber": 1, "Size": 6, "ETag": "part"}]}
        ]
        self.client.complete_multipart_upload.return_value = {"VersionId": "1"}
        native.begin(*self.key, authorize=allow)
        native.put(*self.key, 1, b"signed", authorize=allow)
        self.assertEqual(native.complete(*self.key, authorize=allow), "1")
        publish(self.row)
        self.assertEqual(native.complete(*self.key, authorize=allow), "1")
        self.identity = "2"
        self.client.head_object.return_value = {"VersionId": "2"}
        self.client.get_object.side_effect = lambda **kw: dict(
            VersionId=kw["VersionId"], Body=BytesIO(b"signed")
        )
        self.move()
        self.assertEqual(Upload.objects.get().version, "2")
        with self.assertRaises(d.Conflict):
            native.complete(*self.key, authorize=allow)
        self.client.complete_multipart_upload.assert_called_once()

    def direct_move(self, alias):
        from storeroom import direct

        self.transfer_providers()
        direct.adopt(*self.key, authorize=allow, version="1")
        publish(self.row)
        direct.adopt(*self.key, authorize=allow, version="1")
        self.move(alias)
        self.assertEqual(Upload.objects.get().version, "1")
        with self.assertRaises(PermissionError):
            direct.adopt(*self.key, authorize=lambda *_: False, version="1")
        for version in ("1", None):
            with self.assertRaises(d.Conflict):
                direct.adopt(*self.key, authorize=allow, version=version)
        original = self.row.replica_set.get(name=self.row.name)
        life.promote(*self.key, original.pk, apply=True)
        self.assertEqual(
            direct.adopt(*self.key, authorize=allow, version="1").name, self.row.name
        )

    def test_direct_moved(self):
        self.direct_move("backup")

    def test_direct_same_alias(self):
        self.direct_move("default")

    def test_preview_requires_pin(self):
        from django.core.files.base import ContentFile

        from storeroom.recovery import inspect_upload

        self.backend(versions.S3)
        self.client.head_object.return_value = {"VersionId": "null"}
        with self.assertRaises(ValueError):
            d.write(*self.key, ContentFile(b"signed"))
        self.row.refresh_from_db()
        self.assertNotIn("action", inspect_upload(self.row, verify=False))
        self.assertEqual(inspect_upload(self.row)["content"], "unavailable")
        self.assertNotEqual(inspect_upload(self.row)["action"], "candidate")
        self.client.get_object.assert_not_called()
        self.client.head_object.return_value = {"VersionId": "1"}
        self.assertEqual(inspect_upload(self.row)["action"], "candidate")
        self.assertEqual(self.row.version, "")
        self.assertEqual(Upload.objects.get().version, "")
        self.client.get_object.assert_called_once_with(
            Bucket="test", Key=self.row.name, VersionId="1"
        )
        self.assertEqual(publish(self.row).upload.version, "1")


class ReplicaReceipts(IsolatedStorage):
    def setUp(self):
        super().setUp()
        from django.core.files.base import ContentFile
        from django.core.files.storage import storages

        row = reserve()
        self.key = ("shop", row.pk)
        d.write(*self.key, ContentFile(b"signed"))
        publish(row)
        self.disk = storages["backup"]
        save = self.disk.save
        self.returned = []

        def rename(name, content):
            actual = save(name + "_renamed", content)
            self.returned.append(actual)
            return actual

        self.enterContext(patch.object(self.disk, "save", rename))

    def test_insert_cut(self):
        from django.db import OperationalError, connection

        def fail(run, sql, params, many, context):
            if 'INSERT INTO "storeroom_replica"' in sql:
                raise OperationalError("copy receipt cut")
            return run(sql, params, many, context)

        with (
            connection.execute_wrapper(fail),
            self.assertRaisesRegex(OperationalError, "receipt cut"),
        ):
            life.replicate(*self.key, "backup")
        (actual,) = self.returned
        self.assertTrue(self.disk.exists(actual))
        self.assertEqual(list(ops.untracked("backup")), [])
        self.assertEqual(ops.audit(*self.key)["replicas"], [])
        self.assertEqual(list(ops.pending_copies(*self.key)), [("backup", actual)])
        with self.assertRaises(Upload.DoesNotExist):
            ops.pending_copies("other", self.key[1])
        replica = life.replicate(*self.key, "backup")
        self.assertNotEqual(replica.name, actual)
        self.assertEqual(list(ops.pending_copies(*self.key)), [("backup", actual)])
        self.assertEqual(len(ops.audit(*self.key)["replicas"]), 1)

    def test_receipt_write_failure(self):
        from django.db import OperationalError

        with (
            patch(
                "storeroom.lifecycle.PendingCopy.objects.create",
                side_effect=OperationalError,
            ),
            self.assertRaises(d.LocatorError) as caught,
        ):
            life.replicate(*self.key, "backup")
        self.assertEqual(
            (caught.exception.storage, caught.exception.name),
            ("backup", self.returned[0]),
        )
        self.assertNotIn(self.returned[0], str(caught.exception))
        self.assertTrue(self.disk.exists(self.returned[0]))

    def test_verification_cut(self):
        with (
            patch("storeroom.lifecycle.latest", side_effect=TimeoutError),
            self.assertRaises(TimeoutError),
        ):
            life.replicate(*self.key, "backup")
        self.assertEqual(
            list(ops.pending_copies(*self.key)), [("backup", self.returned[0])]
        )
        self.assertEqual(ops.audit(*self.key)["replicas"], [])

    def test_commit_cut(self):
        from django.db import OperationalError, connection

        with (
            patch.object(connection, "commit", side_effect=OperationalError("abort")),
            self.assertRaises(OperationalError),
        ):
            life.replicate(*self.key, "backup")
        self.assertEqual(
            list(ops.pending_copies(*self.key)), [("backup", self.returned[0])]
        )
        self.assertEqual(ops.audit(*self.key)["replicas"], [])
