"""Run only with the dedicated settings and synthetic aliases."""

import sys
from datetime import timedelta
from functools import partialmethod
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

from django.core.files.base import ContentFile
from django.core.files.storage import storages
from django.db import OperationalError, connection, transaction
from django.test import TransactionTestCase

from storeroom import api, direct, multipart, native, protection, versions
from storeroom import documents as d
from storeroom import lifecycle as life
from storeroom import maintenance as ops
from storeroom.models import Event, Part, Revision, Upload

from .fake import Absent
from .model import PROFILES, Store, conditional_contract

DATA = b"abc"
TENANT = "north"
DOC = "memo"
META = dict(filename="note.txt", author="writer", content_type="text/plain")
DIGEST = sha256(DATA).hexdigest()


def allow(doc, row):
    return doc.tenant == TENANT and doc.key == DOC


def reserve(request="one", expected=0):
    return d.reserve(
        tenant=TENANT,
        key=DOC,
        request=request,
        expected=expected,
        size=len(DATA),
        digest=DIGEST,
        **META,
    )


def cut_name(run, sql, params, many, context):
    if 'SET "name"' in sql:
        raise OperationalError("name cut")
    return run(sql, params, many, context)


class Base(TransactionTestCase):
    def configure(self, name):
        self.profile = PROFILES[name]
        # Replace just the two imports in the adapters, even on SDK-equipped hosts.
        self.enterContext(
            patch.dict(
                sys.modules,
                {
                    "storages.utils": SimpleNamespace(clean_name=lambda value: value),
                    "azure.core.exceptions": SimpleNamespace(
                        ResourceNotFoundError=Absent
                    ),
                },
            )
        )
        root = self.enterContext(TemporaryDirectory())
        mem = {"BACKEND": "experiments.provider_lab.fake.Memory"}
        local = {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
            "OPTIONS": {"location": root},
        }
        providers = {}
        if self.profile.pinned:
            providers["default"] = getattr(versions, self.profile.adapter)
        self.enterContext(
            self.settings(
                STORAGES={"default": local if name == "local" else mem, "backup": mem},
                STOREROOM_PROVIDERS=providers,
            )
        )
        self.enterContext(
            patch.object(
                Upload._meta.pk,
                "get_default",
                side_effect=[UUID(int=i) for i in range(1, 6)],
            )
        )
        self.enterContext(patch.object(life, "uuid4", return_value=UUID(int=99)))
        self.disk = storages["default"]
        self.local = name == "local"
        self.row = reserve()
        self.key = TENANT, self.row.pk

    def publish(self):
        return d.finalize(*self.key, authorize=allow)

    def read(self):
        return d.read_bytes(TENANT, DOC, 1)

    def replace(self, data):
        if self.local:
            Path(self.disk.path(self.row.name)).write_bytes(data)
        else:
            self.disk.log.put(self.row.name, data)

    def metadata(self, row):
        self.assertEqual((row.digest, row.size), (DIGEST, 3))
        self.assertEqual({k: getattr(row, k) for k in META}, META)


class Profiles(Base):
    def contract(self, name):
        self.configure(name)
        expected = {"latest", "read"} if self.profile.pinned else set()
        if name == "s3":
            expected.update({"range_read", "presign", "protect", "retention"})
        self.assertEqual(versions.validate("default"), expected)
        if self.profile.conditional:
            conditional_contract(Store())
        if not self.profile.pinned:
            with self.assertRaises(versions.Unsupported):
                direct.adopt(*self.key, authorize=allow, version="1")
        if name != "s3":
            with self.assertRaises(versions.Unsupported):
                native.begin(*self.key, authorize=allow)
        d.write(*self.key, ContentFile(DATA))
        self.publish()
        self.row.refresh_from_db()
        self.metadata(self.row)
        self.assertEqual(self.row.version, "1" if self.profile.pinned else "")
        self.assertEqual(self.read(), DATA)
        with self.assertRaises(Revision.DoesNotExist):
            d.read_bytes("south", DOC, 1)
        if not self.local:
            self.assertEqual(self.disk.calls, [(self.row.name, DATA)])
        self.replace(b"xyz")
        if self.profile.pinned:
            self.assertEqual(self.read(), DATA)
            if name == "s3":
                with versions.feature("default", "range_read")(
                    self.row.name, "1", 1, 2
                ) as stream:
                    self.assertEqual(stream.read(), b"bc")
        else:
            with self.assertRaises(d.Unverified):
                self.read()
        if self.local:
            self.disk.delete(self.row.name)
        else:
            del self.disk.log.history[self.row.name]
        self.assertEqual(ops.audit(*self.key)["primary"], "missing")
        with self.assertRaises(d.MissingObject):
            self.read()

    def faults(self, name):
        self.configure(name)
        original = self.disk.save

        def partial(key, content):
            original(key, ContentFile(content.read(1)))
            raise TimeoutError

        with patch.object(self.disk, "save", partial), self.assertRaises(TimeoutError):
            d.write(*self.key, ContentFile(DATA))
        with self.assertRaises(d.Unverified):
            self.publish()
        with self.assertRaises(d.Conflict):
            d.write(*self.key, ContentFile(DATA))
        self.assertFalse(Revision.objects.exists())
        d.cancel(*self.key)
        row = reserve("again")
        self.key = TENANT, row.pk

        def lost(key, content):
            original(key, content)
            raise TimeoutError

        with patch.object(self.disk, "save", lost), self.assertRaises(TimeoutError):
            d.write(*self.key, ContentFile(DATA))
        target, method = (self.disk, "open") if self.local else (self.disk.log, "get")
        with (
            patch.object(target, method, side_effect=TimeoutError),
            self.assertRaises(TimeoutError),
        ):
            self.publish()
        self.assertFalse(Event.objects.exists())
        self.assertEqual(self.publish(), self.publish())
        self.assertEqual(Event.objects.count(), 1)
        self.assertEqual(self.read(), DATA)

    def recovery(self, name):
        self.configure(name)
        for expected in [True, False]:
            self.assertIs(
                multipart.put(*self.key, 0, DATA, digest=DIGEST, authorize=allow),
                expected,
            )
        original = self.disk.save
        actual = self.row.name + "_returned"
        with (
            patch.object(self.disk, "save", lambda key, data: original(actual, data)),
            connection.execute_wrapper(cut_name),
            self.assertRaisesRegex(OperationalError, "name cut"),
        ):
            multipart.assemble(*self.key, authorize=allow)
        connection.close()
        self.row.refresh_from_db()
        self.assertEqual(self.row.pending_name, actual)
        with self.assertRaises(d.Conflict):
            self.publish()
        self.assertTrue(ops.recover_locator(*self.key, apply=True))
        rev = self.publish()
        self.row.refresh_from_db()
        self.assertEqual(self.row.name, actual)
        self.metadata(self.row)
        with transaction.atomic():
            life.hold(*self.key, "case", "staff")
            evidence = protection.export_holds(TENANT)
            transaction.set_rollback(True)
        with self.settings(
            STOREROOM_RECOVERY_INCIDENT="drill",
            STOREROOM_HOLD_DIGESTS={TENANT: sha256(evidence).hexdigest()},
        ):
            with self.assertRaises(d.Conflict):
                protection.reconcile_holds(TENANT, evidence + b"x", apply=True)
            with self.assertRaisesRegex(d.Conflict, "Reconcile"):
                life.withdraw(*self.key, "staff", apply=True)
            self.assertEqual(
                protection.reconcile_holds(TENANT, evidence, apply=True), 1
            )
            with self.assertRaisesRegex(d.Conflict, "Protected"):
                life.withdraw(*self.key, "staff", apply=True)

        def restore():
            return api.restore(
                Revision.objects.get(pk=rev.pk),
                expected=1,
                request="again",
                authorize=allow,
                author="writer",
            )

        commit = connection.commit

        def ack():
            commit()
            if Revision.objects.filter(number=2).exists():
                raise OperationalError("lost commit reply")

        with (
            patch.object(connection, "commit", ack),
            self.assertRaisesRegex(OperationalError, "lost commit reply"),
        ):
            restore()
        replica = life.replicate(*self.key, "backup")
        target, method = (self.disk, "open") if self.local else (self.disk.log, "get")
        with patch.object(target, method, side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                ops.collect(*self.key, age=timedelta(), apply=True)
            with self.assertRaises(TimeoutError):
                ops.repair(*self.key, replica.pk, apply=True)
        if self.local:
            self.disk.delete(actual)
        else:
            del self.disk.log.history[actual]
        for apply in [False, True]:
            with self.assertRaises(d.MissingObject):
                ops.collect(*self.key, age=timedelta(), apply=apply)
        self.assertEqual(Part.objects.get().data, DATA)
        ops.repair(*self.key, replica.pk, apply=True)
        self.assertEqual(self.read(), DATA)
        self.assertEqual(ops.collect(*self.key, age=timedelta(), apply=True), 1)
        self.assertEqual(restore().number, 2)
        self.metadata(restore().upload)
        with self.assertRaises(d.Conflict):
            api.restore(
                rev, expected=1, request="again", authorize=allow, author="different"
            )
        self.assertEqual(Revision.objects.count(), 2)
        self.assertEqual(Event.objects.count(), 2)
        with self.assertRaises(d.Conflict):
            life.withdraw(*self.key, "staff", apply=True)


for profile in PROFILES:
    for case in (Profiles.contract, Profiles.faults, Profiles.recovery):
        setattr(
            Profiles, f"test_{profile}_{case.__name__}", partialmethod(case, profile)
        )


class Witnesses(Base):
    def test_conditional_mutant(self):
        conditional_contract(Store())
        with self.assertRaisesRegex(AssertionError, "accepted stale"):
            conditional_contract(Store(ignore_condition=True))

    def test_azure_identity(self):
        self.configure("azure")
        multipart.put(*self.key, 0, DATA, digest=DIGEST, authorize=allow)
        multipart.assemble(*self.key, authorize=allow)
        self.publish()
        self.replace(DATA)
        self.disk.log.history[self.row.name][0] = b"bad"
        with self.assertRaises(d.Unverified):
            ops.collect(*self.key, age=timedelta(), apply=True)
        self.assertEqual(Part.objects.get().data, DATA)
        self.disk.wrong_identity = True
        with versions.feature("default", "read")(self.row.name, "1") as stream:
            with self.assertRaises(AssertionError):
                self.assertEqual(stream.properties.version_id, "1")
            self.assertEqual(stream.properties.version_id, "2")
        self.assertEqual(ops.audit(*self.key)["primary"], "verified")
        self.assertEqual(ops.collect(*self.key, age=timedelta(), apply=True), 1)
        self.disk.wrong_identity = False
        self.assertFalse(Part.objects.exists())
        with self.assertRaises(d.Unverified):
            self.read()

    def test_s3_identity_control(self):
        self.configure("s3")
        d.write(*self.key, ContentFile(DATA))
        self.publish()
        self.disk.wrong_identity = True
        with self.assertRaises(d.Unverified):
            self.read()
        self.assertEqual(ops.audit(*self.key)["primary"], "mismatch")

    def test_gcs_repair(self):
        from storeroom import workers

        self.configure("gcs")
        d.write(*self.key, ContentFile(DATA))
        self.publish()
        life.replicate(*self.key, "backup")

        def worker():
            return next(workers.reconcile(TENANT, limit=1, apply=True))

        self.assertEqual(worker()["action"], "healthy")
        with (
            patch.object(self.disk, "get_blob", side_effect=TimeoutError),
            self.assertRaises(TimeoutError),
        ):
            worker()
        self.assertEqual(Upload.objects.get().storage, "default")
        self.disk.wrong_identity = True
        result = worker()
        self.assertEqual((result["primary"], result["action"]), ("missing", "repaired"))
        self.assertEqual(Upload.objects.get().storage, "backup")
        self.disk.wrong_identity = False
        self.assertEqual(self.disk.log.get(self.row.name, 1), DATA)
        self.assertEqual(ops.audit(*self.key)["replicas"][0]["status"], "verified")

    def test_native_receipt(self):
        self.configure("s3")
        native.begin(*self.key, authorize=allow)
        self.assertEqual(self.disk.mime, META["content_type"])

        def complete():
            return native.complete(*self.key, authorize=allow)

        with self.assertRaises(d.Conflict):
            complete()
        native.put(*self.key, 1, DATA, authorize=allow)
        self.disk.lose_complete = True
        with self.assertRaises(TimeoutError):
            complete()
        self.assertEqual(Upload.objects.get().state, "native")
        self.assertEqual(complete(), "1")
        self.publish()
        self.assertEqual(complete(), "1")
        with self.settings(
            STOREROOM_PROVIDERS={"default": versions.S3, "backup": versions.S3}
        ):
            storages["backup"].version_prefix = "copy-"
            replica = life.replicate(*self.key, "backup")
            life.promote(*self.key, replica.pk, apply=True)
            self.assertEqual(complete(), "copy-1")
            self.assertEqual(
                self.disk.head_object(Bucket="fixture", Key=self.row.name)["VersionId"],
                "1",
            )
            self.assertEqual(self.read(), DATA)
            self.assertEqual(Revision.objects.count(), 1)

    def test_null_preview(self):
        from storeroom.recovery import inspect_upload

        self.configure("s3")
        with patch.object(self.disk, "head_object", return_value={"VersionId": "null"}):
            with self.assertRaises(ValueError):
                d.write(*self.key, ContentFile(DATA))
            self.row.refresh_from_db()
            result = inspect_upload(self.row)
            self.assertEqual(
                (result["content"], result["action"]), ("verified", "candidate")
            )
            with self.assertRaises(ValueError):
                self.publish()
        with patch.object(self.disk, "head_object", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                self.publish()
        self.assertFalse(Revision.objects.exists())
        self.assertEqual(self.publish().upload.version, "1")

    def test_retention_and_adoption(self):
        from datetime import UTC, datetime

        self.configure("s3")
        self.replace(DATA)
        self.replace(b"bad")
        with self.assertRaises(d.Unverified):
            direct.adopt(*self.key, version="2", authorize=allow)
        direct.adopt(*self.key, version="1", authorize=allow)
        self.publish()
        self.assertEqual(self.read(), DATA)
        until = datetime(2099, 1, 1, tzinfo=UTC)
        self.disk.lose_lock = True
        with self.assertRaises(TimeoutError):
            life.enforce(*self.key, until, apply=True)
        self.assertIsNone(Upload.objects.get().locked_until)
        self.assertEqual(life.enforce(*self.key, until), until)
        self.assertEqual(life.enforce(*self.key, until, apply=True), until)
        with self.assertRaises(d.Conflict):
            life.withdraw(*self.key, "staff", apply=True)

    def test_replica_receipt(self):
        from storeroom.models import Replica

        self.configure("local")
        d.write(*self.key, ContentFile(DATA))
        self.publish()

        def fail(run, sql, params, many, context):
            if 'INSERT INTO "storeroom_replica"' in sql:
                raise OperationalError("receipt cut")
            return run(sql, params, many, context)

        canonical = "storeroom/" + UUID(int=99).hex
        with (
            TemporaryDirectory() as root,
            self.settings(
                STORAGES={
                    "default": {
                        "BACKEND": "django.core.files.storage.FileSystemStorage",
                        "OPTIONS": {"location": self.disk.location},
                    },
                    "backup": {
                        "BACKEND": "django.core.files.storage.FileSystemStorage",
                        "OPTIONS": {"location": root},
                    },
                }
            ),
        ):
            disk = storages["backup"]
            with patch.object(
                disk, "get_alternative_name", lambda stem, ext: stem + "_alt" + ext
            ):
                for _ in range(2):
                    with (
                        connection.execute_wrapper(fail),
                        self.assertRaisesRegex(OperationalError, "receipt cut"),
                    ):
                        life.replicate(*self.key, "backup")
            self.assertEqual(list(ops.untracked("backup")), [canonical])
            for name in (canonical, canonical + "_alt"):
                with disk.open(name) as stream:
                    self.assertEqual(stream.read(), DATA)
            self.assertFalse(Replica.objects.exists())
            self.assertEqual(Upload.objects.get().pending_name, "")
            self.assertEqual(self.read(), DATA)

    def test_signing_shape_and_direct_replay(self):
        self.configure("s3")
        with patch.object(
            self.disk, "generate_presigned_url", create=True, return_value="fixture"
        ) as sign:
            direct.put_url(*self.key, authorize=allow)
            params = sign.call_args.kwargs["Params"]
            self.assertEqual(
                params, dict(Bucket="fixture", Key=self.row.name, ContentLength=3)
            )
        self.replace(DATA)
        self.replace(b"bad")
        direct.adopt(*self.key, authorize=allow, version="1")
        self.publish()
        self.assertEqual(self.read(), DATA)
        self.assertEqual(
            direct.adopt(*self.key, authorize=allow, version="1").version, "1"
        )
        with self.settings(
            STOREROOM_PROVIDERS={"default": versions.S3, "backup": versions.S3}
        ):
            storages["backup"].version_prefix = "copy-"
            replica = life.replicate(*self.key, "backup")
            life.promote(*self.key, replica.pk, apply=True)
            with self.assertRaises(d.Conflict):
                direct.adopt(*self.key, authorize=allow, version="1")
            self.assertEqual(self.read(), DATA)
