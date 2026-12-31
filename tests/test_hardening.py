from datetime import timedelta
from unittest.mock import patch

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage as disk
from django.test import TransactionTestCase

from storeroom import documents as d
from storeroom import lifecycle as life
from storeroom import maintenance as ops
from storeroom import multipart
from storeroom.models import Part, Upload

from .test_documents import publish, reserve


def allow(*args):
    return True


class Collection(TransactionTestCase):
    def setUp(self):
        row = reserve()
        self.key = ("shop", row.pk)
        self.name = row.name
        multipart.put(*self.key, 0, b"signed", digest=row.digest, authorize=allow)
        multipart.assemble(*self.key, authorize=allow)
        publish(row)
        life.hold(*self.key, "case", "staff")

    def blocked(self, error):
        for apply in (False, True):
            with self.assertRaises(error):
                ops.collect(*self.key, age=timedelta(), apply=apply)
            self.assertEqual(Part.objects.get().data, b"signed")

    def test_recheck(self):
        self.assertEqual(ops.collect(*self.key, age=timedelta()), 1)
        with patch.object(disk, "open", side_effect=TimeoutError):
            self.blocked(TimeoutError)
        disk.delete(self.name)
        self.blocked(d.MissingObject)
        disk.save(self.name, ContentFile(b"forged"))
        self.blocked(d.Unverified)
        disk.delete(self.name)
        disk.save(self.name, ContentFile(b"signed"))
        self.assertEqual(ops.collect(*self.key, age=timedelta(), apply=True), 1)
        self.assertFalse(Part.objects.exists())
        self.assertEqual(ops.collect(*self.key, age=timedelta(), apply=True), 0)

    def test_changed_pointer(self):
        original = disk.open

        def switch(*args):
            Upload.objects.filter(pk=self.key[1]).update(storage="backup")
            return original(*args)

        with patch.object(disk, "open", switch):
            self.blocked(d.Conflict)
        self.assertEqual(Upload.objects.get().storage, "default")


class Protection(TransactionTestCase):
    def setUp(self):
        row = reserve()
        self.key = ("shop", row.pk)
        d.write(*self.key, ContentFile(b"signed"))
        publish(row)

    def recovery(self, evidence, incident="incident-one"):
        from hashlib import sha256

        return self.settings(
            STOREROOM_RECOVERY_INCIDENT=incident,
            STOREROOM_HOLD_DIGESTS={"shop": sha256(evidence).hexdigest()},
        )

    def test_restored_sql(self):
        from django.db import transaction

        from storeroom.models import Hold, RecoveryClearance
        from storeroom.protection import export_holds, reconcile_holds

        early = export_holds("shop")
        # Save an authoritative snapshot, then return to the earlier SQL state.
        with transaction.atomic():
            life.hold(*self.key, "legal", "staff")
            evidence = export_holds("shop")
            transaction.set_rollback(True)
        self.assertFalse(Hold.objects.exists())
        self.assertEqual(ops.audit(*self.key)["primary"], "verified")
        with self.recovery(evidence):
            for bad in [early, None, evidence + b" ", export_holds("other")]:
                with self.assertRaises(d.Conflict):
                    reconcile_holds("shop", bad, apply=True)
            self.assertEqual(reconcile_holds("shop", evidence), 1)
            self.assertFalse(Hold.objects.exists())
            for fn, args in [
                (life.withdraw, (*self.key, "actor")),
                (ops.collect, self.key),
                (life.release, (*self.key, "legal", "actor")),
            ]:
                with self.assertRaises(d.Conflict):
                    fn(*args)
            with transaction.atomic():
                self.assertEqual(reconcile_holds("shop", evidence, apply=True), 1)
                transaction.set_rollback(True)
            self.assertFalse(RecoveryClearance.objects.exists())
            self.assertFalse(Hold.objects.exists())
            self.assertEqual(reconcile_holds("shop", evidence, apply=True), 1)
            self.assertEqual(reconcile_holds("shop", evidence, apply=True), 0)
            self.assertEqual(export_holds("shop"), evidence)
            with self.assertRaisesRegex(d.Conflict, "Protected"):
                life.withdraw(*self.key, "staff", apply=True)
            with self.assertRaises(d.Conflict):
                life.withdraw("other", self.key[1], "actor", apply=True)
            with self.recovery(evidence, "next"):
                with self.assertRaises(d.Conflict):
                    life.release(*self.key, "legal", "actor")
            self.assertEqual(life.release(*self.key, "legal", "actor"), 1)
            life.withdraw(*self.key, "actor", apply=True)

    def test_changed_placement_or_policy(self):
        from django.db import transaction
        from django.utils import timezone

        from storeroom.models import Hold, RecoveryClearance
        from storeroom.protection import export_holds, reconcile_holds

        replica = life.replicate(*self.key, "backup")
        with transaction.atomic():
            life.hold(*self.key, "legal", "staff")
            life.retain(*self.key, timezone.now() + timedelta(days=1))
            newer = export_holds("shop")
            transaction.set_rollback(True)
        with self.recovery(newer):
            with self.assertRaises(d.Conflict):
                reconcile_holds("shop", newer, apply=True)
            with self.assertRaises(d.Conflict):
                life.promote(*self.key, replica.pk, apply=True)
            with self.assertRaises(d.Conflict):
                publish(Upload.objects.get())
        self.assertFalse(Hold.objects.exists())
        older = export_holds("shop")
        life.promote(*self.key, replica.pk, apply=True)
        with self.recovery(older), self.assertRaises(d.Conflict):
            reconcile_holds("shop", older, apply=True)
        self.assertFalse(RecoveryClearance.objects.exists())

    def test_conflicting_history(self):
        from storeroom.models import RecoveryClearance
        from storeroom.protection import export_holds, reconcile_holds

        early = export_holds("shop")
        life.hold(*self.key, "one", "staff")
        active = export_holds("shop")
        life.release(*self.key, "one", "actor")
        for evidence in (early, active, export_holds("other"), b"{}", b"broken"):
            with self.recovery(evidence), self.assertRaises(d.Conflict):
                reconcile_holds("shop", evidence, apply=True)
        self.assertFalse(RecoveryClearance.objects.exists())
        with (
            self.settings(STOREROOM_RECOVERY_INCIDENT="new"),
            self.assertRaises(d.Conflict),
        ):
            life.withdraw(*self.key, "actor", apply=True)
        current = export_holds("shop")
        with self.recovery(current):
            self.assertEqual(reconcile_holds("shop", current, apply=True), 0)
            life.withdraw(*self.key, "actor", apply=True)


class Locator(TransactionTestCase):
    def setUp(self):
        self.row = reserve()
        self.key = ("shop", self.row.pk)
        self.actual = self.row.name + "_alternate"

    def save(self, cancel=False, fail=()):
        from django.db import OperationalError, connection

        original = disk.save

        def renamed(name, data):
            result = original(self.actual, data)
            if cancel:
                d.cancel(*self.key)
            return result

        def interrupt(run, sql, params, many, context):
            if any(f'SET "{field}"' in sql for field in fail):
                raise OperationalError("cut")
            return run(sql, params, many, context)

        with patch.object(disk, "save", renamed), connection.execute_wrapper(interrupt):
            d.write(*self.key, ContentFile(b"signed"))

    def test_cancel(self):
        self.save(cancel=True)
        self.row.refresh_from_db()
        self.assertEqual((self.row.name, self.row.state), (self.actual, "cancelled"))
        with self.assertRaises(d.Conflict):
            publish(self.row)
        self.assertEqual(ops.collect(*self.key, age=timedelta(), apply=True), 0)
        self.assertTrue(disk.exists(self.actual))

    def test_metadata_failure(self):
        from io import StringIO

        from django.core.management import CommandError, call_command
        from django.db import OperationalError

        from storeroom.recovery import inspect_upload

        self.actual = "storeroom/" + "a" * 32
        with self.assertRaises(OperationalError):
            self.save(fail=["name"])
        self.row.refresh_from_db()
        self.assertEqual(self.row.pending_name, self.actual)
        self.assertEqual(inspect_upload(self.row)["action"], "recover_locator")
        out = StringIO()
        with self.assertRaises(CommandError):
            call_command(
                "storeroom", "verify", tenant="shop", token=str(self.row.pk), stdout=out
            )
        self.assertIn("pending_locator", out.getvalue())
        self.assertNotIn(self.actual, out.getvalue())
        self.assertNotIn(self.actual, ops.untracked("default"))
        with self.assertRaises(d.Conflict):
            publish(self.row)
        with self.assertRaises(Upload.DoesNotExist):
            ops.recover_locator("other", self.row.pk, apply=True)
        self.assertTrue(ops.recover_locator(*self.key))
        self.assertTrue(ops.recover_locator(*self.key, apply=True))
        self.assertFalse(ops.recover_locator(*self.key, apply=True))
        self.assertEqual(publish(self.row), publish(self.row))

    def test_cancel_and_cut(self):
        from django.db import OperationalError

        with self.assertRaises(OperationalError):
            self.save(cancel=True, fail=["name"])
        with self.assertRaises(d.Conflict):
            ops.collect(*self.key, age=timedelta(), apply=True)
        self.assertTrue(ops.recover_locator(*self.key, apply=True))
        with self.assertRaises(d.Conflict):
            publish(self.row)
        self.assertTrue(disk.exists(self.actual))

    def test_receipt_failure(self):
        self.save(fail=["pending_name"])
        self.assertEqual(Upload.objects.get().name, self.actual)
        publish(self.row)

    def test_sql_unavailable(self):
        with self.assertRaises(d.LocatorError) as caught:
            self.save(fail=["pending_name", "name"])
        self.assertEqual(caught.exception.name, self.actual)
        self.assertNotIn(self.actual, str(caught.exception))
        self.assertTrue(disk.exists(self.actual))


class Restore(TransactionTestCase):
    def setUp(self):
        row = reserve()
        d.write("shop", row.pk, ContentFile(b"signed"))
        self.source = publish(row)

    def restore(self, number=1, **overrides):
        from storeroom import api
        from storeroom.models import Revision

        options = dict(request="again", expected=1, author="staff", authorize=allow)
        return api.restore(Revision.objects.get(number=number), **(options | overrides))

    def test_promoted_replay(self):
        from django.db import OperationalError, connection

        from storeroom.models import Event, Revision

        with self.settings(STOREROOM_OUTBOX=True):
            commit = connection.commit

            def lose_reply():
                # A query after commit would start another PostgreSQL transaction
                # before Django has restored autocommit. Lose only the reply.
                publishing = Revision.objects.filter(number=2).exists()
                commit()
                if publishing:
                    raise OperationalError("lost reply")

            with (
                patch.object(connection, "commit", lose_reply),
                self.assertRaisesRegex(OperationalError, "lost reply"),
            ):
                self.restore()
            result = Revision.objects.get(number=2)
            key = ("shop", self.source.upload_id)
            replica = life.replicate(*key, "backup")
            life.promote(*key, replica.pk, apply=True)
            self.assertEqual(self.restore(), result)
            self.assertEqual(result.upload.storage, "default")
            self.assertEqual(Event.objects.count(), 1)
            self.assertEqual(Revision.objects.count(), 2)
            with self.assertRaises(PermissionError):
                self.restore(authorize=lambda *_: False)
            for changed in [dict(expected=2), dict(author="else"), dict(number=2)]:
                with self.assertRaises(d.Conflict):
                    self.restore(**changed)
            self.assertEqual(
                self.restore(request="new", expected=2).upload.storage, "backup"
            )

    def test_identity(self):
        from storeroom import api

        self.restore()
        with self.assertRaises(d.Conflict):
            self.restore(number=2)
        with self.assertRaises(d.Conflict):
            api.publish(
                "shop",
                "agreement",
                ContentFile(b"signed"),
                request="again",
                expected=1,
                author="staff",
                authorize=allow,
            )
        with self.assertRaises(d.Conflict):
            self.restore(request="one", expected=0, author="")


class RecoveryControls(TransactionTestCase):
    def test_worker_loses_race(self):
        from storeroom import workers
        from storeroom.models import Replica

        row = reserve()
        key = ("shop", row.pk)
        d.write(*key, ContentFile(b"signed"))
        publish(row)
        life.replicate(*key, "backup")
        disk.delete(row.name)
        audit = ops.audit

        def stale(*args):
            observation = audit(*args)
            with patch.object(ops, "audit", audit):
                self.assertEqual(
                    next(workers.reconcile("shop", apply=True, limit=1))["action"],
                    "repaired",
                )
            return observation

        with (
            patch.object(ops, "audit", stale),
            self.assertRaisesRegex(d.Conflict, "healthy"),
        ):
            next(workers.reconcile("shop", apply=True, limit=1))
        self.assertEqual(Replica.objects.count(), 2)
        self.assertEqual(d.read_bytes("shop", "agreement", 1), b"signed")

    def test_external_part_preserved(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from django.core.management import CommandError, call_command

        row = reserve()
        key = ("shop", row.pk)
        with (
            TemporaryDirectory() as root,
            self.settings(
                STOREROOM_STAGE="local",
                STOREROOM_STAGES={"local": ("storeroom.stage.Directory", root)},
            ),
        ):
            multipart.put(*key, 0, b"signed", digest=row.digest, authorize=allow)
            multipart.assemble(*key, authorize=allow)
            publish(row)
            disk.delete(row.name)
            for apply in (False, True):
                with self.assertRaises(CommandError):
                    call_command(
                        "storeroom_maintenance",
                        "collect",
                        tenant="shop",
                        token=str(row.pk),
                        hours=0,
                        apply=apply,
                    )
                self.assertEqual(
                    (Path(root) / Part.objects.get().locator).read_bytes(), b"signed"
                )
