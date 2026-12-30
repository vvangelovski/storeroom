from datetime import timedelta
from importlib.util import find_spec
from io import BytesIO, StringIO
from unittest import skipUnless
from unittest.mock import Mock, patch

from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.management import CommandError, call_command
from django.test import RequestFactory, TransactionTestCase
from django.utils import timezone

from storeroom import (
    direct,
    lifecycle,
    maintenance,
    moves,
    policies,
    versions,
    workers,
)
from storeroom import documents as d
from storeroom.contrib import backroom, rooms

from .test_documents import publish, reserve


def allow(*args):
    return True


def fail(*args):
    raise TimeoutError


class Review(TransactionTestCase):
    def setUp(self):
        self.row = reserve()
        self.key = "shop", self.row.pk

    def store(self):
        d.write(*self.key, ContentFile(b"signed"))

    def test_dashboard(self):
        class Base:
            def get_urls(self):
                return []

            def admin_view(self, view):
                return view

            def each_context(self, request):
                return {}

        class Site(backroom.StoreroomMixin, Base):
            pass

        site = Site()
        req = RequestFactory().get("/?state=reserved")
        view = site.get_urls()[0].callback
        with self.assertRaises(PermissionDenied):
            view(req)
        site.storeroom_tenant = lambda _: "shop"
        req.user = Mock()
        with patch.object(backroom, "render") as render:
            view(req)
            self.assertEqual(list(render.call_args.args[2]["page"]), [self.row])

    def test_bridge(self):
        self.store()
        planner = Mock()
        store = Mock()
        with patch.dict(
            "sys.modules",
            {
                "ledgerroom": Mock(),
                "ledgerroom.django.store": store,
                "mailroom.planner": planner,
            },
        ):
            rev = rooms.publish(
                *self.key, authorize=allow, routes=lambda ref: [ref["revision"]]
            )
        self.assertEqual(planner.enqueue.call_args.kwargs["routes"](), [1])
        store.DjangoStore.return_value.append.assert_called_once()
        ref = dict(document=rev.document.key, revision=1, digest="wrong")
        with self.assertRaises(PermissionError):
            rooms.open_reference("shop", ref, authorize=lambda _: False)
        with self.assertRaises(d.Unverified):
            rooms.open_reference("shop", ref, authorize=allow)
        ref["digest"] = self.row.digest
        with rooms.open_reference("shop", ref, authorize=allow) as f:
            self.assertEqual(f.read(), b"signed")

    def test_worker(self):
        self.store()
        with self.settings(STOREROOM_OUTBOX=True):
            publish(self.row)

        def run(action, **kw):
            out = StringIO()
            call_command("storeroom_worker", action, tenant="shop", stdout=out, **kw)
            return out.getvalue()

        self.assertIn("pending", run("metrics"))
        self.assertIn(str(self.row.pk), run("reconcile"))
        for handler in [None, "tests.test_review.fail"]:
            with (
                self.settings(STOREROOM_EVENT_HANDLER=handler),
                self.assertRaises(CommandError),
            ):
                run("dispatch", apply=True)
        with self.assertRaises(CommandError):
            run("metrics", apply=True)
        with self.assertRaises(ValueError):
            workers.dispatch("shop", allow, limit=0)

    def test_move_protected(self):
        self.store()
        publish(self.row)
        until = timezone.now() + timedelta(days=1)
        with self.assertRaises(ValueError):
            lifecycle.hold(*self.key, "", "a")
        for fn in [lifecycle.retain, lifecycle.enforce]:
            with self.assertRaises(ValueError):
                fn(*self.key, timezone.now())
        with self.assertRaises(ValueError):
            maintenance.collect(*self.key, age=timedelta(days=-1))
        with self.assertRaises(ValueError):
            maintenance.expire(*self.key, idle=timedelta())
        with self.assertRaises(d.Conflict):
            maintenance.expire(*self.key)
        with self.assertRaises(d.Conflict):
            moves.prepare(*self.key, "x", "default")
        step = moves.prepare(*self.key, "x", "backup")
        replica = lifecycle.replicate(*self.key, "backup")
        d.Upload.objects.filter(pk=self.row.pk).update(locked_until=until)
        with self.assertRaises(d.Conflict):
            moves.advance("shop", step.pk)
        with self.assertRaises(d.Conflict):
            lifecycle.promote(*self.key, replica.pk, apply=True)
        with self.assertRaises(d.Conflict):
            policies.migrate(*self.key, "backup", apply=True)
        self.assertFalse(policies.migrate(*self.key, "default")["changed"])
        d.Upload.objects.filter(pk=self.row.pk).update(locked_until=None)
        lifecycle.promote(*self.key, replica.pk, apply=True)
        for inspect in [True, False]:
            with self.assertRaises(d.Conflict):
                moves.advance("shop", step.pk, inspect=inspect)

    @skipUnless(find_spec("storages") and find_spec("botocore"), "S3")
    def test_pinned_contract(self):
        from botocore.exceptions import ClientError

        storage = Mock(gzip=False, bucket_name="trial")
        storage._normalize_name.side_effect = lambda n: n
        backend = versions.S3(storage)
        client = backend.client
        client.exceptions.ClientError = ClientError
        client.get_bucket_versioning.return_value = {}
        with self.assertRaises(versions.Unsupported):
            backend.presign("x", 1, 1)
        client.get_bucket_versioning.return_value = {"Status": "Enabled"}
        client.get_object.return_value = dict(VersionId="v", Body=BytesIO(b"signed"))
        with self.settings(STOREROOM_PROVIDERS={"default": lambda _: backend}):
            with self.assertRaises(ValueError):
                direct.put_url(*self.key, authorize=allow, seconds=0)
            direct.put_url(*self.key, authorize=allow)
            client.generate_presigned_url.assert_called_once()
            with self.assertRaises(PermissionError):
                direct.adopt(*self.key, authorize=lambda *_: False)
            for _ in range(2):
                self.assertEqual(
                    direct.adopt(*self.key, authorize=allow, version="v").version, "v"
                )
            with self.assertRaises(d.Conflict):
                direct.adopt(*self.key, authorize=allow, version="other")
            with self.assertRaises(d.Conflict):
                direct.put_url(*self.key, authorize=allow)
            client.get_object.return_value["Body"] = BytesIO(b"signed")
            publish(self.row)
            until = timezone.now() + timedelta(days=3)
            client.get_object_retention.side_effect = [
                ClientError(
                    {"Error": {"Code": "NoSuchObjectLockConfiguration"}}, "get"
                ),
                {},
                {"Retention": {"Mode": "COMPLIANCE", "RetainUntilDate": until}},
            ]
            self.assertIsNone(lifecycle.enforce(*self.key, until))
            self.assertEqual(lifecycle.enforce(*self.key, until, apply=True), until)
            client.put_object_retention.assert_called_once()
            client.get_object_retention.side_effect = None
            client.get_object_retention.return_value = {
                "Retention": {"Mode": "GOVERNANCE"}
            }
            with self.assertRaises(versions.Unsupported):
                backend.retention("x", "v")
            with self.assertRaises(d.Unverified):
                backend.range_read("x", "v", 0, 2)
            client.get_object.side_effect = ClientError(
                {"Error": {"Code": "NoSuchVersion"}}, "get"
            )
            with self.assertRaises(d.MissingObject):
                backend.read("x", "v")

    def test_capability_errors(self):
        class Incomplete:
            def __init__(self, storage):
                pass

        with self.settings(STOREROOM_PROVIDERS={"default": Incomplete}):
            with self.assertRaises(versions.Unsupported):
                versions.validate("default")
        with self.settings(STOREROOM_PROVIDERS={"default": "storeroom.versions.Azure"}):
            self.assertEqual(versions.validate("default"), {"read", "latest"})
        for factory in [versions.GCS, versions.S3]:
            with self.assertRaises((versions.Unsupported, ValueError)):
                factory(Mock(gzip=True))
        storage = Mock(gzip=False)
        storage.bucket.get_blob.return_value = None
        with self.assertRaises(d.MissingObject):
            versions.GCS(storage).read("x", "1")

    def test_move_batch(self):
        from storeroom.models import Move

        self.store()
        publish(self.row)

        def run(action, tenant="shop", **options):
            out = StringIO()
            call_command(
                "storeroom_move",
                action,
                tenant=tenant,
                batch="one",
                stdout=out,
                **options,
            )
            return out.getvalue()

        args = dict(source="default", destination="backup")
        self.assertIn(str(self.row.pk), run("plan", **args))
        self.assertFalse(Move.objects.exists())
        run("plan", **args, apply=True)
        with self.assertRaises(CommandError):
            run("plan", **args, apply=True)
        with self.assertRaises(CommandError):
            run("advance", "wrong", apply=True)
        self.assertIn("planned", run("inspect"))
        self.assertIn("moved", run("advance", apply=True))
        self.assertIn("reverted", run("rollback", apply=True))
