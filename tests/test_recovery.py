import json
from io import StringIO
from unittest.mock import patch

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage as storage
from django.core.management import CommandError, call_command
from django.test import TransactionTestCase, override_settings

from storeroom.documents import cancel, write
from storeroom.models import Revision, Upload

from .test_documents import publish, reserve


def allow(doc, row):
    return doc.tenant == "shop" and row.request == "one"


class Recovery(TransactionTestCase):
    def setUp(self):
        self.row = reserve()
        self.token = str(self.row.pk)
        write("shop", self.token, ContentFile(b"signed"))

    def cmd(self, action="reconcile", tenant="shop", **kwargs):
        self.out = StringIO()
        call_command("storeroom", action, tenant=tenant, stdout=self.out, **kwargs)
        return [json.loads(line) for line in self.out.getvalue().splitlines()]

    def test_reservation_is_not_corruption(self):
        pending = reserve("waiting")
        result = self.cmd("verify", token=str(pending.pk))[0]
        self.assertEqual(result["content"], "not_written")
        self.assertEqual(result["action"], "none")

    def test_scope(self):
        with patch("storeroom.recovery._verify", side_effect=AssertionError):
            self.assertNotIn("content", self.cmd("inspect")[0])
        self.assertEqual(self.cmd(tenant="south"), [])
        self.assertEqual(self.cmd(older_than=3600), [])
        with self.assertRaises(CommandError):
            self.cmd(tenant="south", token=self.token, apply=True)
        with self.assertRaises(CommandError):
            self.cmd(apply=True)
        with self.assertRaises(CommandError):
            self.cmd("verify", token=self.token, apply=True)
        with self.assertRaises(CommandError):
            self.cmd(token=self.token, apply=True)
        with (
            self.settings(STOREROOM_AUTHORIZE_RECOVERY=lambda *args: False),
            self.assertRaises(CommandError),
        ):
            self.cmd(token=self.token, apply=True)
        self.assertFalse(Revision.objects.exists())

    @override_settings(STOREROOM_AUTHORIZE_RECOVERY=__name__ + ".allow")
    def test_recover(self):
        Upload.objects.update(state="writing")
        self.assertEqual(self.cmd()[0]["action"], "candidate")
        self.assertFalse(Revision.objects.exists())
        for _ in range(2):
            self.assertEqual(self.cmd(token=self.token, apply=True)[0]["revision"], 1)
        self.assertEqual(Revision.objects.count(), 1)
        self.assertEqual(self.cmd(), [])
        self.assertEqual(self.cmd("verify")[0]["content"], "verified")

    @override_settings(STOREROOM_AUTHORIZE_RECOVERY=allow)
    def test_stale_and_cancelled(self):
        other = reserve("other")
        write("shop", other.pk, ContentFile(b"signed"))
        publish(other)
        self.assertEqual(self.cmd()[0]["action"], "stale")
        with self.assertRaises(CommandError):
            self.cmd(token=self.token, apply=True)
        cancel("shop", self.token)
        with self.assertRaises(CommandError):
            self.cmd(token=self.token, apply=True)
        self.assertTrue(storage.exists(self.row.name))

    def test_failures(self):
        with (
            patch("storeroom.recovery._verify", side_effect=OSError("sensitive")),
            self.assertRaises(CommandError),
        ):
            self.cmd("verify")
        self.assertNotIn("sensitive", self.out.getvalue())
        self.assertEqual(json.loads(self.out.getvalue())["content"], "unavailable")
        storage.delete(self.row.name)
        with self.assertRaises(CommandError):
            self.cmd()
        self.assertEqual(json.loads(self.out.getvalue())["content"], "missing")
        storage.save(self.row.name, ContentFile(b"forged"))
        with self.assertRaises(CommandError):
            self.cmd(token=self.token, apply=True)
        self.assertEqual(json.loads(self.out.getvalue())["content"], "mismatch")
        self.assertFalse(Revision.objects.exists())
