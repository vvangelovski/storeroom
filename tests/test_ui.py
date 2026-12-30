from hashlib import sha256
from importlib.util import find_spec
from io import StringIO
from unittest import skipUnless

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TransactionTestCase, override_settings

from examples.contracts.models import Contract
from storeroom.models import Document, Revision

from .test_downloads import Session


@override_settings(
    ROOT_URLCONF="storeroom.ui",
    MIDDLEWARE=["tests.test_downloads.Session"],
    STOREROOM_TENANT="tests.test_downloads.tenant",
    STOREROOM_CAN_DOWNLOAD="tests.test_downloads.allowed",
    STOREROOM_CAN_RESTORE=lambda *_: True,
    STOREROOM_FILE_TARGET=lambda request, name: ("agreement", 0),
    TEMPLATES=[
        dict(BACKEND="django.template.backends.django.DjangoTemplates", APP_DIRS=True)
    ],
    STATIC_URL="/assets/",
)
class Browser(TransactionTestCase):
    def setUp(self):
        Session.actor = 1
        Session.tenant = "shop"

    def test_ui(self):
        strict = Client(enforce_csrf_checks=True)
        self.assertContains(strict.get("/files/"), "multiple")
        self.assertEqual(strict.post("/files/").status_code, 403)
        args = dict(name="<img>", digest=sha256(b"ok").hexdigest(), size=2)

        def post(**extra):
            return self.client.post("/files/", dict(args, **extra)).json()

        self.assertEqual(post()["received"], [])
        post(part=0, block=SimpleUploadedFile("x", b"ok"), checksum=args["digest"])
        self.assertEqual(post()["received"], [[0, args["digest"]]])
        self.assertEqual(post(finish=1), {"revision": 1})
        self.assertEqual(post(), {"revision": 1})
        path = f"/history/{Document.objects.get().pk}/"
        self.assertContains(self.client.get(path), "&lt;img&gt;")
        restore = dict(expected=1, number=1)
        self.assertEqual(strict.post(path, restore).status_code, 403)
        with self.settings(STOREROOM_CAN_RESTORE=None):
            self.assertEqual(self.client.post(path, restore).status_code, 403)
        self.assertEqual(self.client.post(path, restore).status_code, 302)
        self.assertContains(
            self.client.get(path, {"left": 1, "right": 2}), "Same recorded content"
        )
        Session.tenant = "other"
        self.assertEqual(self.client.get(path).status_code, 403)
        self.assertEqual(self.client.post(path, restore).status_code, 403)
        Session.actor = None
        self.assertEqual(self.client.get("/files/").status_code, 403)

    def test_import(self):
        doc = Document.objects.create(key="agreement", tenant="shop")
        contract = Contract.objects.create(
            tenant="shop", agreement=doc, legacy=SimpleUploadedFile("f", b"ok")
        )
        for apply in [False, True, True]:
            out = StringIO()
            call_command(
                "storeroom_import",
                "contracts.Contract",
                "legacy",
                tenant="shop",
                apply=apply,
                stdout=out,
            )
            self.assertEqual(Revision.objects.count(), int(apply))
            self.assertIn("contracts.contract:legacy:", out.getvalue())
        rev = Contract._meta.get_field("agreement").publish(
            contract,
            SimpleUploadedFile("f", b"ok"),
            request="a",
            expected=0,
            authorize=lambda *_: True,
        )
        self.assertEqual(rev.number, 1)

    @skipUnless(find_spec("rest_framework"), "DRF")
    def test_rest(self):
        from storeroom.contrib.rest import Publication

        serializer = Publication(
            data=dict(file=SimpleUploadedFile("a", b"ok"), request_id="id", expected=0),
            context=dict(tenant="shop", key="a", authorize=lambda *_: True),
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        self.assertEqual(serializer.data, {"number": 1})

    def test_bad_request(self):
        with self.settings(STOREROOM_FILE_TARGET=None):
            self.assertEqual(self.client.get("/files/").status_code, 403)
        with self.settings(STOREROOM_FILE_TARGET=lambda *_: None):
            self.assertEqual(
                self.client.post("/files/", {"name": "a"}).status_code, 403
            )
        self.assertEqual(self.client.post("/files/").status_code, 400)
        self.assertEqual(
            self.client.post("/files/", {"name": "a", "size": 1 << 25}).status_code, 413
        )
        bad = dict(name="a", size=2, digest="a" * 64, finish=1)
        self.assertEqual(self.client.post("/files/", bad).status_code, 409)
        self.assertEqual(self.client.post("/history/1/").status_code, 400)
        with self.settings(STOREROOM_CAN_DOWNLOAD=None):
            self.assertEqual(self.client.get("/history/1/").status_code, 403)

    @skipUnless(find_spec("rest_framework"), "DRF")
    def test_rest_denied(self):
        from rest_framework.exceptions import PermissionDenied, ValidationError

        from storeroom.contrib.rest import Publication

        for expected, error in [(0, PermissionDenied), (1, ValidationError)]:
            serializer = Publication(
                data=dict(
                    file=SimpleUploadedFile("a", b"ok"),
                    request_id="id",
                    expected=expected,
                ),
                context=dict(tenant="shop", key="a", authorize=lambda *_: False),
            )
            serializer.is_valid(raise_exception=True)
            with self.assertRaises(error):
                serializer.save()
