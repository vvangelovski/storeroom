import os
from datetime import timedelta
from hashlib import sha256
from unittest import skipUnless
from unittest.mock import patch
from urllib.request import Request, urlopen

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage as storage
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from storeroom import direct, lifecycle, versions
from storeroom import documents as d
from storeroom.models import Upload

from .test_documents import publish, reserve


def allow(doc, row):
    return True


class Transfer(TransactionTestCase):
    def test_metadata(self):
        args = dict(
            tenant="shop",
            key="agreement",
            request="a",
            expected=0,
            digest=sha256(b"ok").hexdigest(),
            size=2,
            filename="order.pdf",
            author="staff",
            content_type="application/pdf",
        )
        for bad in (
            {"filename": "../bad"},
            {"filename": "hello\r\n"},
            {"content_type": "text/html;bad"},
            {"author": "x" * 129},
        ):
            with self.assertRaises(ValueError):
                d.reserve(**(args | bad))
        row = d.reserve(**args)
        with self.assertRaises(d.Conflict):
            d.reserve(**(args | {"author": "other"}))
        d.write("shop", row.pk, ContentFile(b"ok"))
        self.assertEqual(publish(row).upload.filename, "order.pdf")

    def test_fail_closed(self):
        row = reserve()
        self.assertFalse(versions.capabilities("default"))
        with self.assertRaises(versions.Unsupported):
            direct.put_url("shop", row.pk, authorize=allow)
        with self.assertRaises(PermissionError):
            direct.put_url("shop", row.pk, authorize=lambda *_: 1)
        with self.assertRaises(Upload.DoesNotExist):
            direct.adopt("else", row.pk, authorize=allow)
        with self.assertRaises(d.Unverified):
            direct.adopt("shop", row.pk, authorize=allow)
        d.write("shop", row.pk, ContentFile(b"signed"))
        publish(row)
        with self.assertRaises(d.Conflict):
            lifecycle.enforce("shop", row.pk, timezone.now() + timedelta(days=1))

    @skipUnless(os.getenv("STOREROOM_S3"), "RustFS")
    @override_settings(STOREROOM_VERSIONED_ALIASES=["default"])
    def test_direct(self):
        row = reserve()
        args = ("shop", row.pk)
        url = direct.put_url(*args, authorize=allow)

        def put(data):
            with urlopen(Request(url, data=data, method="PUT"), timeout=8) as r:
                return r.headers["x-amz-version-id"]

        put(b"forged")
        with self.assertRaises(d.Unverified):
            direct.adopt(*args, authorize=allow)
        version = put(b"signed")
        self.assertTrue(version)
        put(b"newest")
        adopted = direct.adopt(*args, authorize=allow, version=version)
        self.assertEqual(adopted.version, version)
        with self.assertRaises(d.Conflict):
            direct.adopt(*args, authorize=allow, version="different")
        with self.assertRaises(PermissionError):
            d.finalize(*args, authorize=lambda *_: False)
        publish(row)
        with d.open_revision("shop", "agreement", 1) as source:
            self.assertEqual(source.read(), b"signed")
        with versions.feature("default", "range_read")(
            row.name, version, 1, 3
        ) as source:
            self.assertEqual(source.read(), b"ign")

    @skipUnless(os.getenv("STOREROOM_S3"), "RustFS")
    @override_settings(STOREROOM_VERSIONED_ALIASES=["default"])
    def test_retention(self):
        row = reserve()
        args = ("shop", row.pk)
        d.write(*args, ContentFile(b"signed"))
        publish(row)
        until = (timezone.now() + timedelta(minutes=3)).replace(microsecond=0)
        self.assertIsNone(lifecycle.enforce(*args, until))
        self.assertGreaterEqual(lifecycle.enforce(*args, until, apply=True), until)
        row.refresh_from_db()
        self.assertGreaterEqual(row.locked_until, until)
        with self.assertRaises(d.Conflict):
            lifecycle.withdraw(*args, "admin", apply=True)
        provider = versions.provider("default")
        with self.assertRaises(
            storage.connection.meta.client.exceptions.ClientError
        ) as error:
            provider.client.delete_object(
                **provider.params(row.name), VersionId=row.version
            )
        self.assertEqual(
            error.exception.response["ResponseMetadata"]["HTTPStatusCode"], 403
        )

    @skipUnless(os.getenv("STOREROOM_S3"), "RustFS")
    @override_settings(
        STOREROOM_VERSIONED_ALIASES=["default"], STOREROOM_PINNED_RANGES=["default"]
    )
    def test_large_transfer(self):
        import base64
        from time import perf_counter

        from django.test import RequestFactory

        from storeroom.downloads import _response

        data = b"0123456789abcdef" * 1048576
        row = reserve(data=data)
        args = ("shop", row.pk)
        start = perf_counter()
        url = direct.put_url(*args, authorize=allow)
        with urlopen(Request(url, data=data, method="PUT"), timeout=30) as reply:
            version = reply.headers["x-amz-version-id"]
        put = perf_counter()
        provider = versions.provider("default")
        head = provider.client.head_object(
            **provider.params(row.name), VersionId=version, ChecksumMode="ENABLED"
        )
        match = (
            head.get("ChecksumSHA256")
            == base64.b64encode(sha256(data).digest()).decode()
        )
        direct.adopt(*args, authorize=allow, version=version)
        revision = publish(row)
        published = perf_counter()
        request = RequestFactory().get("/", HTTP_RANGE="bytes=-65536")
        with patch("storeroom.downloads.open_revision", side_effect=AssertionError):
            response = _response(request, revision)
            self.assertEqual(response.status_code, 206)
            self.assertEqual(b"".join(response.streaming_content), data[-65536:])
            response.close()
        print(
            "16 MiB direct PUT, adoption+publication, 64 KiB range (s)",
            round(put - start, 3),
            round(published - put, 3),
            round(perf_counter() - published, 3),
            "matching provider SHA256",
            match,
        )

    def test_no_false_lock(self):
        from io import BytesIO

        class Backend:
            def __init__(self, storage):
                pass

            def latest(self, name):
                return "fixed"

            def read(self, name, version):
                return BytesIO(b"signed")

            def retention(self, name, version):
                return None

            def protect(self, name, version, until):
                pass

        with self.settings(STOREROOM_PROVIDERS={"default": Backend}):
            row = reserve()
            args = ("shop", row.pk)
            direct.adopt(*args, authorize=allow)
            publish(row)
            with self.assertRaises(d.Conflict):
                lifecycle.enforce(*args, timezone.now() + timedelta(days=1), apply=True)
            row.refresh_from_db()
            self.assertIsNone(row.locked_until)
