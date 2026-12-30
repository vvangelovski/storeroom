import tracemalloc
from hashlib import sha256
from tempfile import TemporaryFile

from django.core.files import File
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TransactionTestCase, override_settings
from django.urls import path

from storeroom.contrib.fieldroom import submit
from storeroom.contrib.frontroom import upload
from storeroom.documents import Conflict, open_revision
from storeroom.models import Revision

from .test_downloads import Session

urlpatterns = [path("upload/", upload)]


@override_settings(
    ROOT_URLCONF=__name__,
    MIDDLEWARE=["tests.test_downloads.Session"],
    STOREROOM_TENANT="tests.test_downloads.tenant",
    STOREROOM_UPLOAD_TARGET=lambda request: ("doc", 0),
)
class Clients(TransactionTestCase):
    def test_submit(self):
        Session.tenant = "shop"
        Session.actor = 1

        def post(client):
            return client.post(
                "/upload/",
                {"request_id": "one", "file": SimpleUploadedFile("a", b"sample")},
            )

        self.assertEqual(post(Client(enforce_csrf_checks=True)).status_code, 403)
        for _ in range(2):
            self.assertEqual(post(self.client).json(), {"revision": 1})
        self.assertEqual(Revision.objects.count(), 1)
        with self.settings(STOREROOM_MAX_BYTES=1):
            self.assertEqual(post(self.client).status_code, 413)
        with self.settings(STOREROOM_UPLOAD_TARGET=None):
            self.assertEqual(post(self.client).status_code, 403)

    def test_stream(self):
        block = b"z" * 65536
        digest = sha256()
        with TemporaryFile() as f:
            for _ in range(256):
                digest.update(block)
                f.write(block)
            args = dict(
                tenant="t",
                key="scan",
                request_id="device:1",
                expected=0,
                digest=digest.hexdigest(),
                size=f.tell(),
                content=File(f),
                authorize=lambda *args: True,
                storage="backup",
            )
            f.seek(0)
            first = submit(**args)
            self.assertEqual(first, submit(**args))
            with self.assertRaises(Conflict):
                submit(**dict(args, request_id="device:2"))
            with self.assertRaises(PermissionError):
                submit(**dict(args, authorize=lambda *a: False))
        tracemalloc.start()
        try:
            with open_revision("t", "scan", 1) as stream:
                self.assertEqual(sha256_stream(stream), digest.digest())
            self.assertLess(tracemalloc.get_traced_memory()[1], 5 * 1024 * 1024)
        finally:
            tracemalloc.stop()


def sha256_stream(stream):
    result = sha256()
    while data := stream.read(65536):
        result.update(data)
    return result.digest()
