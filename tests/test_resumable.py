from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
from io import StringIO
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage as storage
from django.core.files.storage import storages
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import TransactionTestCase
from django.utils import timezone

from storeroom import documents as d
from storeroom import lifecycle
from storeroom import maintenance as ops
from storeroom import multipart as mp
from storeroom.models import Part, Upload
from storeroom.recovery import inspect_upload

from .test_documents import publish, reserve


def allow(*args):
    return True


class Resumable(TransactionTestCase):
    def setUp(self):
        self.row = reserve()
        self.key = ("shop", self.row.pk)

    def put(self, data=b"signed", index=0):
        return mp.put(
            *self.key, index, data, digest=sha256(data).hexdigest(), authorize=allow
        )

    def test_resume(self):
        first = b"x" * mp.CHUNK
        self.row = reserve("large", data=first + b"end")
        self.key = ("shop", self.row.pk)
        self.assertTrue(self.put(b"end", 1))
        self.assertFalse(self.put(b"end", 1))
        self.assertEqual(mp.status(*self.key, authorize=allow)["count"], 2)
        with self.assertRaises(d.Conflict):
            mp.assemble(*self.key, authorize=allow)
        self.put(first)
        mp.assemble(*self.key, authorize=allow)
        publish(self.row)
        with d.open_revision("shop", "agreement", 1) as f:
            self.assertEqual(f.read(), first + b"end")
        self.assertEqual(ops.collect(*self.key), 0)
        self.assertEqual(ops.collect(*self.key, age=timedelta()), 2)
        self.assertEqual(Part.objects.count(), 2)
        self.assertEqual(ops.collect(*self.key, age=timedelta(), apply=True), 2)
        self.assertEqual(ops.collect(*self.key, age=timedelta(), apply=True), 0)
        self.assertEqual(ops.audit(*self.key)["primary"], "verified")

    def test_identity(self):
        with self.assertRaises(Upload.DoesNotExist):
            mp.status("other", self.row.pk, authorize=allow)
        with self.assertRaises(PermissionError):
            mp.status(*self.key, authorize=lambda *a: 1)
        with self.assertRaises(d.Unverified):
            mp.put(*self.key, 0, b"signed", digest="bad", authorize=allow)
        for data, index in [(b"", 0), (b"short", 0), (b"signed", 1), (b"signed", True)]:
            with self.assertRaises(ValueError):
                self.put(data, index)
        self.assertFalse(Part.objects.exists())

    def test_modes(self):
        self.put()
        self.row.refresh_from_db()
        self.assertEqual(inspect_upload(self.row)["action"], "resume")
        with self.assertRaises(d.Conflict):
            d.write(*self.key, ContentFile(b"signed"))
        with self.assertRaises(d.Conflict):
            self.put(b"forged")
        with self.assertRaises(d.Conflict):
            ops.collect(*self.key, age=timedelta(), apply=True)
        d.cancel(*self.key)
        with self.assertRaises(d.Conflict):
            mp.assemble(*self.key, authorize=allow)
        call_command(
            "storeroom_maintenance",
            "collect",
            tenant="shop",
            token=str(self.row.pk),
            hours=0,
            apply=True,
            stdout=StringIO(),
        )
        self.assertFalse(Part.objects.exists())

    def test_expiry_rechecks_activity(self):
        self.put()
        self.assertFalse(ops.expire(*self.key, apply=True))
        Part.objects.update(created=timezone.now() - timedelta(days=8))
        self.assertTrue(ops.expire(*self.key))
        self.assertEqual(Upload.objects.get().state, "staging")
        call_command(
            "storeroom_maintenance",
            "expire",
            tenant="shop",
            token=str(self.row.pk),
            apply=True,
            stdout=StringIO(),
        )
        self.assertEqual(Upload.objects.get().state, "cancelled")
        self.assertEqual(Part.objects.count(), 1)
        self.assertEqual(ops.collect(*self.key, apply=True), 1)

    def test_corruption(self):
        self.put(b"forged")
        with self.assertRaises(d.Unverified):
            mp.assemble(*self.key, authorize=allow)
        self.assertFalse(storage.exists(self.row.name))

    def test_empty(self):
        row = reserve("empty", data=b"")
        mp.assemble("shop", row.pk, authorize=allow)
        publish(row)

    def test_interrupted_ack(self):
        self.put()
        with (
            patch("storeroom.documents.latest", side_effect=TimeoutError),
            self.assertRaises(TimeoutError),
        ):
            mp.assemble(*self.key, authorize=allow)
        self.assertEqual(publish(self.row).number, 1)

    @skipUnless(connection.vendor == "postgresql", "server")
    def test_concurrent_replay(self):
        def worker(_):
            try:
                return self.put()
            finally:
                connection.close()

        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(pool.map(worker, range(2)), [True, False])


class Disaster(TransactionTestCase):
    def setUp(self):
        self.row = reserve()
        self.key = ("shop", self.row.pk)
        d.write(*self.key, ContentFile(b"signed"))
        publish(self.row)
        self.replica = lifecycle.replicate(*self.key, "backup")

    def test_inventory(self):
        name = storages["backup"].save("storeroom/" + uuid4().hex, ContentFile(b"x"))
        unknown = list(ops.untracked("backup"))
        self.assertIn(name, unknown)
        self.assertNotIn(self.replica.name, unknown)
        self.assertTrue(storages["backup"].exists(name))

    def test_repair(self):
        with self.assertRaises(d.Conflict):
            ops.repair(*self.key, self.replica.pk, apply=True)
        storage.delete(self.row.name)
        with self.assertRaises(CommandError):
            call_command(
                "storeroom_maintenance", "audit", tenant="shop", stdout=StringIO()
            )
        ops.repair(*self.key, self.replica.pk)
        self.assertEqual(ops.audit(*self.key)["primary"], "missing")
        call_command(
            "storeroom_maintenance",
            "repair",
            tenant="shop",
            token=str(self.row.pk),
            replica=self.replica.pk,
            apply=True,
            stdout=StringIO(),
        )
        report = ops.audit(*self.key)
        self.assertEqual(report["primary"], "verified")
        self.assertEqual([r["status"] for r in report["replicas"]], ["missing"])

    def test_locked(self):
        storage.delete(self.row.name)
        Upload.objects.update(locked_until=timezone.now() + timedelta(days=1))
        with self.assertRaises(d.Conflict):
            ops.repair(*self.key, self.replica.pk, apply=True)

    def test_provider_failure(self):
        with (
            patch("storeroom.documents._verify", side_effect=TimeoutError("private")),
            self.assertRaisesRegex(CommandError, "Check failed"),
        ):
            call_command("storeroom_maintenance", "audit", tenant="shop")

    def test_bad_replica(self):
        storage.delete(self.row.name)
        storages["backup"].delete(self.replica.name)
        with self.assertRaises(d.Unverified):
            ops.repair(*self.key, self.replica.pk, apply=True)
        self.assertEqual(Upload.objects.get().storage, "default")

    def test_no_bulk_apply(self):
        for action in ("repair", "collect", "audit"):
            with self.assertRaises(CommandError):
                call_command("storeroom_maintenance", action, tenant="shop", apply=True)
