import os
from datetime import timedelta
from unittest import skipUnless

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage as storage
from django.core.files.storage import storages
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from storeroom import documents as d
from storeroom import lifecycle as life
from storeroom.models import Revision, Upload

from .test_documents import publish, reserve


class Lifecycle(TransactionTestCase):
    def setUp(self):
        self.row = reserve()
        self.key = ("shop", self.row.pk)
        d.write(*self.key, ContentFile(b"signed"))
        publish(self.row)
        self.row.refresh_from_db()

    def test_move(self):
        replica = life.replicate(*self.key, "backup")
        life.promote(*self.key, replica.pk)
        self.row.refresh_from_db()
        self.assertEqual(self.row.storage, "default")
        storage.delete(self.row.name)
        life.promote(*self.key, replica.pk, apply=True)
        with d.open_revision("shop", "agreement", 1) as f:
            self.assertEqual(f.read(), b"signed")
        self.assertEqual(self.row.replica_set.count(), 2)
        with self.assertRaises(Upload.DoesNotExist):
            life.promote("else", self.row.pk, replica.pk, apply=True)

    def test_corrupt(self):
        replica = life.replicate(*self.key, "backup")
        storages["backup"].delete(replica.name)
        with self.assertRaises(d.Unverified):
            life.promote(*self.key, replica.pk, apply=True)
        self.assertEqual(Upload.objects.get().storage, "default")

    def test_holds(self):
        for ref in ("a", "b"):
            life.hold(*self.key, ref, "staff")
        life.release(*self.key, "a", "staff")
        with self.assertRaises(d.Conflict):
            life.withdraw(*self.key, "staff", apply=True)
        life.release(*self.key, "b", "staff")
        life.withdraw(*self.key, "staff")
        self.assertIsNone(Upload.objects.get().withdrawn)
        life.withdraw(*self.key, "staff", apply=True)
        with self.assertRaises(Revision.DoesNotExist):
            d.open_revision("shop", "agreement", 1)
        self.assertTrue(storage.exists(self.row.name))

    def test_retention(self):
        life.retain(*self.key, timezone.now() + timedelta(days=3))
        with self.assertRaises(d.Conflict):
            life.retain(*self.key, timezone.now() + timedelta(days=1))
        with self.assertRaises(d.Conflict):
            life.withdraw(*self.key, "staff", apply=True)

    @skipUnless(os.getenv("STOREROOM_S3"), "RustFS")
    def test_pin(self):
        with override_settings(STOREROOM_VERSIONED_ALIASES=["default"]):
            row = reserve("next", 1)
            d.write("shop", row.pk, ContentFile(b"signed"))
            publish(row)
            row.refresh_from_db()
            self.assertTrue(row.version)
            storage.save(row.name, ContentFile(b"forged"))
            storage.delete(row.name)
            with d.open_revision("shop", "agreement", 2) as f:
                self.assertEqual(f.read(), b"signed")
