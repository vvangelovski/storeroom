"""Small, stateful provider doubles. No SDK, transport or account."""

import sys
from contextlib import redirect_stdout
from io import BytesIO, StringIO
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.core.files.base import ContentFile
from django.core.files.storage import storages

from ci import gcs
from ci.sandbox import cleanup
from storeroom import documents as d
from storeroom import moves, native, versions
from storeroom.models import Replica, Revision, Upload

from .test_documents import publish, reserve
from .test_provider_safety import IsolatedStorage, allow


class Gone(Exception):
    response = {"Error": {"Code": "NoSuchUpload"}}


class Parts(versions.S3):
    """One synthetic session with one part per page and logical time."""

    exceptions = SimpleNamespace(ClientError=Gone)

    def __init__(self):
        self.client = self
        self.parts = {}
        self.objects = {}
        self.tick = 0
        self.cut = None
        self.active = False

    def params(self, name):
        return dict(Bucket="fixture", Key=name)

    def get_bucket_versioning(self, **kw):
        return {"Status": "Enabled"}

    def create_multipart_upload(self, **kw):
        self.active = True
        self.key = kw["Key"]
        return {"UploadId": "session"}

    def check(self, kw):
        if kw != dict(self.params(self.key), UploadId="session"):
            raise PermissionError
        if not self.active:
            raise Gone

    def upload_part(self, PartNumber, Body, **kw):
        self.check(kw)
        self.tick += 1
        self.parts[PartNumber] = (Body, str(self.tick))
        return {"ETag": str(self.tick)}

    def get_paginator(self, operation):
        if operation != "list_parts":
            raise ValueError
        return self

    def paginate(self, **kw):
        self.check(kw)
        for i, n in enumerate(sorted(self.parts)):
            if self.cut == i:
                raise TimeoutError
            body, tag = self.parts[n]
            yield dict(
                Parts=[dict(PartNumber=n, Size=len(body), ETag=tag)],
                IsTruncated=i + 1 < len(self.parts) or self.cut == "lost",
            )

    def complete_multipart_upload(self, MultipartUpload, **kw):
        self.check(kw)
        if MultipartUpload["Parts"] != [
            dict(PartNumber=n, ETag=self.parts[n][1]) for n in sorted(self.parts)
        ]:
            raise ValueError
        self.active = False
        self.tick += 1
        self.objects[str(self.tick)] = b"".join(
            self.parts[n][0] for n in sorted(self.parts)
        )
        raise TimeoutError

    def head_object(self, **kw):
        return {"VersionId": next(reversed(self.objects))}

    def get_object(self, VersionId, **kw):
        return dict(VersionId=VersionId, Body=BytesIO(self.objects[VersionId]))


class Offline(IsolatedStorage):
    def setUp(self):
        super().setUp()
        self.s3 = Parts()
        self.enterContext(
            self.settings(STOREROOM_PROVIDERS={"default": lambda _: self.s3})
        )
        self.enterContext(patch.object(native, "CHUNK", 3))
        self.row = reserve()
        self.key = ("shop", self.row.pk)

    def start(self):
        native.begin(*self.key, authorize=allow)
        for n, b in [(2, b"ned"), (1, b"sig")]:
            native.put(*self.key, n, b, authorize=allow)

    def finish(self):
        return native.complete(*self.key, authorize=allow)

    def test_resume(self):
        self.start()
        self.s3.cut = 1
        with self.assertRaises(TimeoutError):
            self.finish()
        self.assertTrue(self.s3.active)
        self.s3.cut = None
        self.assertEqual(
            native.status(*self.key, authorize=allow), [(1, 3, "2"), (2, 3, "1")]
        )
        with self.assertRaises(TimeoutError):
            self.finish()
        self.assertEqual(Upload.objects.get().state, "native")
        self.assertEqual(self.finish(), "3")
        self.s3.objects["4"] = b"forged"
        self.assertEqual(self.finish(), "3")
        self.assertEqual(publish(self.row), publish(self.row))
        self.assertEqual(Revision.objects.count(), 1)
        self.assertEqual(d.read_bytes("shop", "agreement", 1), b"signed")

    def test_truncated(self):
        self.start()
        self.s3.cut = "lost"
        with self.assertRaises(d.Conflict):
            self.finish()
        self.assertTrue(self.s3.active)
        self.assertFalse(self.s3.objects)

    def test_replaced_before_ack(self):
        self.start()
        with self.assertRaises(TimeoutError):
            self.finish()
        self.s3.objects["4"] = b"forged"
        with self.assertRaises(d.Unverified):
            self.finish()
        self.assertEqual(Upload.objects.get().state, "native")
        self.assertFalse(Revision.objects.exists())
        self.assertEqual(self.s3.objects, {"3": b"signed", "4": b"forged"})

    def test_cleanup_refusals(self):
        client = Mock()
        prefix = "storeroom-trial/" + "a" * 32
        name = "storeroom/" + "b" * 32
        receipt = dict(name=name, version="3")
        key = prefix + "/" + name
        for other, version, uploads in [
            (key, "4", []),
            ("other", "3", []),
            (key, "3", [{"Key": key}]),
        ]:
            client.list_object_versions.return_value = dict(
                IsTruncated=False, Versions=[dict(Key=other, VersionId=version)]
            )
            client.list_multipart_uploads.return_value = dict(
                IsTruncated=False, Uploads=uploads
            )
            with self.assertRaises(RuntimeError):
                cleanup(client, "fixture", prefix, receipt)
            client.delete_object.assert_not_called()

    def test_move(self):
        self.start()
        with self.assertRaises(TimeoutError):
            self.finish()
        self.finish()
        revision = publish(self.row)
        step = moves.prepare(*self.key, "batch", "backup")
        args = ("shop", step.pk)
        with (
            patch("storeroom.lifecycle.promote", side_effect=TimeoutError),
            self.assertRaises(TimeoutError),
        ):
            moves.advance(*args)
        step.refresh_from_db()
        self.assertEqual(step.state, "copied")
        self.assertEqual(Upload.objects.get().version, "3")
        self.assertEqual(moves.advance(*args, inspect=True), "copied")
        self.assertEqual(moves.advance(*args), "moved")
        self.assertEqual(moves.advance(*args), "moved")
        self.assertEqual(Replica.objects.filter(storage="backup").count(), 1)
        self.assertEqual(d.read_bytes("shop", "agreement", 1), b"signed")
        self.s3.objects["3"] = b"forged"
        with self.assertRaises(d.Unverified):
            moves.advance(*args, rollback=True)
        self.assertEqual(Upload.objects.get().storage, "backup")
        self.assertEqual(d.read_bytes("shop", "agreement", 1), b"signed")
        self.s3.objects["3"] = b"signed"
        self.assertEqual(moves.advance(*args, rollback=True), "reverted")
        self.assertEqual(moves.advance(*args, rollback=True), "reverted")
        self.assertEqual(Revision.objects.get(), revision)
        row = Upload.objects.get()
        self.assertEqual(
            (row.storage, row.name, row.version), ("default", self.row.name, "3")
        )
        self.assertEqual(d.read_bytes("shop", "agreement", 1), b"signed")

    def test_matrix(self):
        for factory in (versions.S3, versions.Compatible, versions.Azure, versions.GCS):
            storage = Mock(gzip=False)
            with self.settings(
                STOREROOM_PROVIDERS={
                    "default": lambda _, make=factory, s=storage: make(s)
                }
            ):
                expected = {"latest", "read"}
                if factory is versions.S3:
                    expected.update(("protect", "retention", "range_read", "presign"))
                self.assertEqual(versions.validate("default"), expected)
                for feature in ["lease", "conditional_write"]:
                    with self.assertRaises(versions.Unsupported):
                        versions.feature("default", feature)
        self.assertFalse(versions.validate("backup"))

    def test_generation_conditions(self):
        bucket = Mock()
        bucket.name = gcs.BUCKET
        blob = bucket.blob.return_value
        prefix = "storeroom-trial/" + "a" * 32
        blob.name = prefix + "/probe"
        self.enterContext(
            patch.object(gcs, "uuid4", return_value=SimpleNamespace(hex="a" * 32))
        )

        def create(data, *, if_generation_match, **kw):
            if if_generation_match != current[0]:
                raise PermissionError("create conflict")
            current[:] = [7, data]
            blob.generation = 7

        def read(*, if_generation_match, raw_download):
            current[:] = [8, b"replacement"]
            if if_generation_match != current[0]:
                raise PermissionError("read conflict")
            return current[1]

        blob.upload_from_string.side_effect = create
        blob.download_as_bytes.side_effect = read
        for current, message in [
            ([8, b"replacement"], "create conflict"),
            ([0, None], "read conflict"),
        ]:
            bucket.list_blobs.side_effect = [[], [blob]]
            with (
                redirect_stdout(StringIO()),
                self.assertRaisesRegex(PermissionError, message),
            ):
                gcs.probe(bucket, True)
            self.assertEqual(current, [8, b"replacement"])
            blob.delete.assert_not_called()
        blob.download_as_bytes.assert_called_once_with(
            if_generation_match=7, raw_download=True
        )

    def test_timeout_after_save(self):
        def save(name, content):
            self.s3.objects["1"] = content.read()
            raise TimeoutError

        with (
            patch.object(storages["default"], "save", save),
            self.assertRaises(TimeoutError),
        ):
            d.write(*self.key, ContentFile(b"signed"))
        self.assertEqual(Upload.objects.get().state, "writing")
        with self.assertRaises(d.Conflict):
            d.write(*self.key, ContentFile(b"signed"))
        self.assertEqual(publish(self.row), publish(self.row))
        self.assertEqual(Upload.objects.get().version, "1")
        self.assertEqual(d.read_bytes("shop", "agreement", 1), b"signed")

    def test_null_recovery(self):
        self.start()
        self.s3.active = False
        self.s3.objects["null"] = b"signed"
        with patch.object(self.s3, "get_object") as read, self.assertRaises(ValueError):
            self.finish()
        read.assert_not_called()
        self.assertEqual(Upload.objects.get().state, "native")

    def test_azure_etag(self):
        self.azure_conflict("e1", "owner", "stale ETag")

    def test_azure_lease(self):
        self.azure_conflict("e2", "peer", "lease conflict")

    def azure_conflict(self, etag, lease, message):
        # The storage owner supplies write preconditions, outside VersionProvider.
        storage = Mock()
        storage._get_valid_path.side_effect = str
        self.enterContext(
            patch.dict(
                sys.modules,
                {
                    "azure.core.exceptions": SimpleNamespace(
                        ResourceNotFoundError=FileNotFoundError
                    )
                },
            )
        )
        self.enterContext(
            self.settings(
                STOREROOM_PROVIDERS={"default": lambda _: versions.Azure(storage)}
            )
        )
        objects = {"v1": b"signed", "v2": b"newest"}
        blob = storage.client.get_blob_client.return_value
        blob.get_blob_properties.return_value.version_id = "v1"
        stream = BytesIO(objects["v1"])
        stream.properties = {"version_id": "v1"}
        blob.download_blob.return_value = stream

        def save(name, content):
            if etag != "e2":
                raise PermissionError("stale ETag")
            if lease != "owner":
                raise PermissionError("lease conflict")
            objects["v3"] = content.read()
            return name

        with (
            patch.object(storages["default"], "save", save),
            self.assertRaisesRegex(PermissionError, message),
        ):
            d.write(*self.key, ContentFile(b"signed"))
        self.assertEqual(Upload.objects.get().state, "writing")
        self.assertFalse(Revision.objects.exists())
        self.assertEqual(objects, {"v1": b"signed", "v2": b"newest"})
        with versions.provider("default").read("key", "v1") as source:
            self.assertEqual(source.read(), b"signed")
        storage.client.get_blob_client.assert_called_once_with("key", version_id="v1")
