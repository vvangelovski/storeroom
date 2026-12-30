import time
from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.test import RequestFactory, TransactionTestCase, override_settings
from django.urls import include, path

from storeroom.documents import write
from storeroom.downloads import download_url

from .test_documents import publish, reserve

urlpatterns = [path("files/", include("storeroom.urls"))]


class Session:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.user = SimpleNamespace(
            pk=self.actor, is_authenticated=self.actor is not None
        )
        request.tenant = self.tenant
        return self.get_response(request)


def tenant(request):
    return request.tenant


def allowed(request, revision):
    return request.user.pk == 1 and revision.document.key == "agreement"


@override_settings(
    ROOT_URLCONF=__name__,
    MIDDLEWARE=[__name__ + ".Session"],
    STOREROOM_TENANT=__name__ + ".tenant",
    STOREROOM_CAN_DOWNLOAD=__name__ + ".allowed",
)
class Downloads(TransactionTestCase):
    def setUp(self):
        Session.actor = 1
        Session.tenant = "shop"
        self.request = RequestFactory().get("/")
        self.request.user = SimpleNamespace(pk=1, is_authenticated=True)
        self.request.tenant = "shop"
        self.row = reserve()
        write("shop", self.row.pk, ContentFile(b"signed"))
        publish(self.row)
        self.url = download_url(self.request, "agreement", 1)

    def test_pinned(self):
        new = reserve("new", 1, b"later")
        write("shop", new.pk, ContentFile(b"later"))
        publish(new)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertEqual(b"".join(response.streaming_content), b"signed")
        self.assertEqual(self.client.post(self.url).status_code, 405)

    def test_denied_before_storage(self):
        with patch("storeroom.downloads.open_revision") as read:
            for policy in (None, lambda *args: False, lambda *args: 1):
                with self.settings(STOREROOM_CAN_DOWNLOAD=policy):
                    with self.assertRaises(PermissionDenied):
                        download_url(self.request, "agreement", 1)
                    self.assertEqual(self.client.get(self.url).status_code, 404)
            with self.settings(STOREROOM_CAN_DOWNLOAD=lambda *args: True):
                for actor, scope in ((2, "shop"), (None, "shop"), (1, "south")):
                    Session.actor, Session.tenant = actor, scope
                    self.assertEqual(self.client.get(self.url).status_code, 404)
            Session.actor, Session.tenant = 1, "shop"
            self.assertEqual(self.client.get(self.url + "x").status_code, 404)
            with patch("django.core.signing.time.time", return_value=time.time() + 301):
                self.assertEqual(self.client.get(self.url).status_code, 404)
            read.assert_not_called()

    def test_integrity(self):
        default_storage.delete(self.row.name)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        default_storage.save(self.row.name, ContentFile(b"forged"))
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_ranges(self):
        for header, want in [
            ("bytes=1-3", b"ign"),
            ("bytes=-2", b"ed"),
            ("bytes=3-", b"ned"),
            ("bytes=4-100", b"ed"),
        ]:
            r = self.client.get(self.url, HTTP_RANGE=header)
            self.assertEqual(r.status_code, 206)
            self.assertEqual(b"".join(r.streaming_content), want)
            self.assertEqual(int(r["Content-Length"]), len(want))
        for invalid in (
            "bytes=6-",
            "bytes=-0",
            "bytes=3-1",
            "bytes=0-2,4-5",
            "bytes=-",
        ):
            r = self.client.get(self.url, HTTP_RANGE=invalid)
            self.assertEqual(r.status_code, 416)
            self.assertEqual(r["Content-Range"], "bytes */6")
        self.assertEqual(self.client.head(self.url)["Content-Length"], "6")
        Session.actor = 9
        self.assertEqual(
            self.client.get(self.url, HTTP_RANGE="bytes=-2").status_code, 404
        )

    def test_metadata_response(self):
        from hashlib import sha256

        from storeroom import documents

        row = documents.reserve(
            tenant="shop",
            key="agreement",
            request="two",
            expected=1,
            size=3,
            digest=sha256(b"pdf").hexdigest(),
            filename="record.pdf",
            content_type="application/pdf",
            author="1",
        )
        write("shop", row.pk, ContentFile(b"pdf"))
        publish(row)
        link = download_url(self.request, "agreement", 2)
        response = self.client.get(link)
        self.assertIn("record.pdf", response["Content-Disposition"])
        self.assertEqual(response["Content-Type"], "application/octet-stream")
        response.close()
        with self.settings(STOREROOM_DOWNLOAD_TYPES=["application/pdf"]):
            response = self.client.get(link, HTTP_RANGE="bytes=1-")
            self.assertEqual(response["Content-Type"], "application/pdf")
            self.assertEqual(b"".join(response.streaming_content), b"df")
