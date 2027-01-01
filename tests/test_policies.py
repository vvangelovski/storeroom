from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import StringIO
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management import CommandError, call_command
from django.db import connection, transaction
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from storeroom import documents as d
from storeroom import lifecycle, policies, workers
from storeroom.models import Event, Quota, Revision, Upload

from .test_documents import publish, reserve


def stored():
    row = reserve()
    d.write("shop", row.pk, ContentFile(b"signed"))
    return row


class Policies(TransactionTestCase):
    @override_settings(STOREROOM_QUOTAS=True)
    def test_quota(self):
        Quota.objects.create(tenant="shop", limit=6)
        row = reserve()
        self.assertEqual(row, reserve())
        with self.assertRaises(d.Conflict):
            reserve("too-large")
        d.cancel("shop", row.pk)
        reserve("next")
        self.assertEqual(policies.usage("shop")["charged"], 6)
        self.assertEqual(policies.usage("other")["charged"], 0)

    def test_transition(self):
        row = stored()
        publish(row)
        Revision.objects.update(published=timezone.now() - timedelta(days=90))
        policy = policies.Placement("default", "backup", "archive")
        self.assertFalse(policy.transition("shop", row.pk)["changed"])
        self.assertTrue(policy.transition("shop", row.pk, apply=True)["changed"])
        self.assertFalse(policy.transition("shop", row.pk, apply=True)["changed"])
        self.assertEqual(reserve(), row)
        Revision.objects.update(published=timezone.now() - timedelta(days=390))
        self.assertEqual(policy.transition("shop", row.pk)["to"], "archive")
        with d.open_revision("shop", "agreement", 1) as source:
            self.assertEqual(source.read(), b"signed")

    def test_recovery_page(self):
        row = stored()
        publish(row)
        lifecycle.replicate("shop", row.pk, "backup")
        default_storage.delete(row.name)
        self.assertEqual(next(workers.reconcile("shop"))["action"], "candidate")
        self.assertEqual(
            next(workers.reconcile("shop", apply=True))["action"], "repaired"
        )
        self.assertEqual(next(workers.reconcile("shop"))["action"], "degraded")
        self.assertEqual(list(workers.reconcile("shop", after=row.pk)), [])

    def test_quarantine(self):
        row = stored()
        with (
            self.settings(STOREROOM_SCANNER=lambda stream: stream.read() != b"signed"),
            self.assertRaises(d.Unverified),
        ):
            publish(row)
        row.refresh_from_db()
        self.assertEqual(row.state, "quarantined")
        with self.assertRaises(d.Conflict):
            publish(row)
        with self.assertRaises(Revision.DoesNotExist):
            d.open_revision("shop", "agreement", 1)

    def test_scanner_unavailable(self):
        row = stored()
        with (
            self.settings(STOREROOM_SCANNER=lambda stream: None),
            self.assertRaises(d.Unverified),
        ):
            publish(row)
        self.assertFalse(Revision.objects.exists())
        with self.settings(STOREROOM_SCANNER=lambda stream: True):
            publish(row)


@override_settings(STOREROOM_OUTBOX=True)
class Delivery(TransactionTestCase):
    def test_rollback_and_retry(self):
        row = stored()
        with transaction.atomic():
            publish(row)
            transaction.set_rollback(True)
        self.assertFalse(Event.objects.exists())
        publish(row)
        publish(row)
        self.assertEqual(Event.objects.count(), 1)

        def unavailable(payload):
            raise TimeoutError

        self.assertEqual(workers.dispatch("shop", unavailable)["failed"], 1)
        self.assertEqual(workers.metrics("shop")["retrying"], 1)
        self.assertEqual(workers.metrics("other")["pending"], 0)
        Event.objects.update(available=timezone.now())
        received = []
        with self.settings(STOREROOM_EVENT_HANDLER=received.append):
            call_command(
                "storeroom_worker",
                "dispatch",
                tenant="shop",
                apply=True,
                stdout=StringIO(),
            )
        self.assertEqual(received[0]["token"], str(row.pk))
        self.assertEqual(workers.metrics("shop")["pending"], 0)

    def test_process_exit_and_stale_lease(self):
        publish(stored())

        def exit_worker(payload):
            raise SystemExit

        with self.assertRaises(SystemExit):
            workers.dispatch("shop", exit_worker)
        self.assertEqual(workers.metrics("shop")["due"], 0)
        Event.objects.update(available=timezone.now())

        def takeover(payload):
            Event.objects.update(lease=uuid4())

        self.assertEqual(workers.dispatch("shop", takeover)["lost"], 1)
        self.assertIsNone(Event.objects.get().delivered)

    def test_no_implicit_dispatch(self):
        with self.assertRaises(CommandError):
            call_command("storeroom_worker", "dispatch", tenant="shop")

    def test_failed_insert(self):
        row = stored()
        with (
            patch.object(Event.objects, "create", side_effect=RuntimeError),
            self.assertRaises(RuntimeError),
        ):
            publish(row)
        self.assertFalse(Revision.objects.exists())
        self.assertEqual(publish(row).number, 1)


class FastRead(TransactionTestCase):
    def test_checked(self):
        publish(stored())
        self.assertEqual(d.read_bytes("shop", "agreement", 1), b"signed")
        with self.assertRaises(ValueError):
            d.read_bytes("shop", "agreement", 1, limit=5)
        with self.assertRaises(Revision.DoesNotExist):
            d.read_bytes("else", "agreement", 1)
        Upload.objects.update(digest="0" * 64)
        with self.assertRaises(d.Unverified):
            d.read_bytes("shop", "agreement", 1)

    def test_short_reads(self):
        from io import BytesIO

        class Short(BytesIO):
            def read(self, n):
                return super().read(min(2, n))

        publish(stored())
        with patch("storeroom.documents.object_source", return_value=Short(b"signed")):
            self.assertEqual(d.read_bytes("shop", "agreement", 1), b"signed")
        with (
            patch("storeroom.documents.object_source", return_value=Short(b"signed!")),
            self.assertRaises(d.Unverified),
        ):
            d.read_bytes("shop", "agreement", 1)


@skipUnless(connection.vendor == "postgresql", "PostgreSQL row locking")
class Concurrency(TransactionTestCase):
    def race(self, operation):
        barrier = Barrier(2, timeout=10)

        def run(n):
            try:
                barrier.wait()
                return operation(n)
            finally:
                connection.close()

        with ThreadPoolExecutor(2) as pool:
            return list(pool.map(run, range(2)))

    @override_settings(STOREROOM_QUOTAS=True)
    def test_quota_serializes_different_documents(self):
        Quota.objects.create(tenant="shop", limit=6)

        def attempt(n):
            try:
                d.reserve(
                    tenant="shop",
                    key=str(n),
                    request="same",
                    expected=0,
                    digest="0" * 64,
                    size=6,
                )
            except d.Conflict:
                return False
            return True

        self.assertCountEqual(self.race(attempt), [True, False])

    @override_settings(STOREROOM_OUTBOX=True)
    def test_one_worker_claims_event(self):
        publish(stored())
        calls = []
        self.race(lambda _: workers.dispatch("shop", calls.append))
        self.assertEqual(len(calls), 1)

    def test_retention_only_increases(self):
        row = stored()
        publish(row)
        base = timezone.now() + timedelta(days=1)

        def attempt(n):
            try:
                lifecycle.retain("shop", row.pk, base + timedelta(days=n))
            except d.Conflict:
                if n:
                    raise

        self.race(attempt)
        row.refresh_from_db()
        self.assertEqual(row.retain_until, base + timedelta(days=1))


@override_settings(STOREROOM_OUTBOX=True)
class PublicationOrder(TransactionTestCase):
    def test_event_failure(self):
        row = stored()
        create = Event.objects.create

        def fail_after_insert(**kwargs):
            create(**kwargs)
            raise RuntimeError("event insert interrupted")

        with (
            patch.object(Event.objects, "create", side_effect=fail_after_insert),
            self.assertRaisesRegex(RuntimeError, "event insert interrupted"),
        ):
            publish(row)
        row.refresh_from_db()
        self.assertEqual((row.document.head, row.state), (0, "stored"))
        self.assertFalse(Revision.objects.exists())
        self.assertFalse(Event.objects.exists())
        result = publish(row)
        self.assertEqual(publish(row), result)
        self.assertEqual(Event.objects.get().revision, result)
        self.assertEqual(Revision.objects.get().number, 1)

    def test_competing_reservations(self):
        first = stored()
        second = reserve("other", data=b"new")
        d.write("shop", second.pk, ContentFile(b"new"))
        winner = publish(second)
        with self.assertRaises(d.Conflict):
            publish(first)
        first.refresh_from_db()
        self.assertEqual((first.document.head, first.state), (1, "stored"))
        self.assertEqual(d.read_bytes("shop", "agreement", 1), b"new")
        self.assertEqual(publish(second), winner)
        self.assertEqual(Event.objects.get().revision, winner)
        self.assertEqual(Revision.objects.get().upload_id, second.pk)
