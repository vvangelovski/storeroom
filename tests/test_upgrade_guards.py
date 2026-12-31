from hashlib import sha256
from tempfile import TemporaryDirectory

from django.test import TransactionTestCase

from storeroom import documents as d
from storeroom import lifecycle as life
from storeroom import multipart, protection, workers
from storeroom.models import Event

from .test_documents import publish, reserve


class DispatchGuard(TransactionTestCase):
    def test_recovered_queue(self):
        with (
            TemporaryDirectory() as root,
            self.settings(STOREROOM_OUTBOX=True, MEDIA_ROOT=root),
        ):
            row = reserve()
            key = ("shop", row.pk)
            multipart.put(
                *key, 0, b"signed", digest=row.digest, authorize=lambda *_: True
            )
            multipart.assemble(*key, authorize=lambda *_: True)
            publish(row)
            life.hold(*key, "case", "staff")
            evidence = protection.export_holds("shop")
            received = []
            with self.settings(
                STOREROOM_RECOVERY_INCIDENT="new",
                STOREROOM_HOLD_DIGESTS={"shop": sha256(evidence).hexdigest()},
            ):
                with self.assertRaises(d.Conflict):
                    workers.dispatch("shop", received.append, limit=1)
                self.assertEqual(received, [])
                self.assertEqual(Event.objects.get().attempts, 0)
                protection.reconcile_holds("shop", evidence, apply=True)
                with (
                    self.settings(STOREROOM_RECOVERY_INCIDENT="rotated"),
                    self.assertRaises(d.Conflict),
                ):
                    workers.dispatch("shop", received.append, limit=1)
                self.assertEqual(
                    workers.dispatch("shop", received.append, limit=1)["delivered"], 1
                )
                with self.assertRaises(d.Conflict):
                    life.withdraw(*key, "staff", apply=True)
