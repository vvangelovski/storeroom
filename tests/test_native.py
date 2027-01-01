import os
from importlib.util import find_spec
from unittest import skipUnless
from unittest.mock import patch

from django.test import TransactionTestCase

from storeroom import documents as d
from storeroom import native

from .test_documents import publish, reserve


def allow(*args):
    return True


@skipUnless(find_spec("moto") and find_spec("storages"), "moto and django-storages")
class Native(TransactionTestCase):
    def setUp(self):
        import boto3
        from moto import mock_aws

        mock = mock_aws()
        mock.start()
        self.addCleanup(mock.stop)
        self.client = boto3.client("s3", region_name="us-east-1")
        self.client.create_bucket(Bucket="storeroom-test")
        self.client.put_bucket_versioning(
            Bucket="storeroom-test", VersioningConfiguration={"Status": "Enabled"}
        )
        self.enterContext(
            self.settings(
                STOREROOM_VERSIONED_ALIASES=["default"],
                STORAGES={
                    "local": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
                    "default": {
                        "BACKEND": "storages.backends.s3.S3Storage",
                        "OPTIONS": {
                            "bucket_name": "storeroom-test",
                            "region_name": "us-east-1",
                        },
                    },
                },
            )
        )

    def test_provider_gate(self):
        from experiments.beta.qualify import qualify
        from storeroom import versions

        with self.settings(STOREROOM_VERSIONED_ALIASES=[], STOREROOM_PROVIDERS={}):
            with self.assertRaises(versions.Unsupported):
                qualify("default", "local", expected={"read"})
            self.assertNotIn("upload", qualify("default", "local", expected=set()))
            report = qualify("default", "local", expected=set(), write=True)
            self.assertFalse(report["primary"]["version"])
        with self.settings(STOREROOM_PROVIDERS={"default": versions.Compatible}):
            report = qualify(
                "default", "local", expected={"latest", "read"}, write=True
            )
            self.assertTrue(report["primary"]["version"])

    def test_two_versioned_sandboxes(self):
        from uuid import uuid4

        from django.core.files.storage import storages

        from ci.provider import interrupt
        from ci.sandbox import cleanup, peer_receipt
        from experiments.beta.qualify import qualify
        from storeroom import versions

        buckets = {"default": "storeroom-test", "backup": "storeroom-other"}
        self.client.create_bucket(Bucket=buckets["backup"])
        self.client.put_bucket_versioning(
            Bucket=buckets["backup"], VersioningConfiguration={"Status": "Enabled"}
        )
        aliases = {
            alias: {
                "BACKEND": "storages.backends.s3.S3Storage",
                "OPTIONS": dict(
                    bucket_name=bucket,
                    region_name="us-east-1",
                    location="storeroom-trial/" + uuid4().hex,
                ),
            }
            for alias, bucket in buckets.items()
        }
        with self.settings(
            STORAGES=aliases,
            STOREROOM_PROVIDERS={"default": versions.S3, "backup": versions.Compatible},
        ):
            report = qualify(
                "default",
                "backup",
                expected={
                    "latest",
                    "read",
                    "range_read",
                    "presign",
                    "protect",
                    "retention",
                },
                write=True,
            )
            interrupt(storages["default"].connection.meta.client, report["tenant"])
            other = peer_receipt(report)
            for receipt in [report["primary"], other]:
                alias = receipt["storage"]
                cleanup(
                    self.client,
                    buckets[alias],
                    aliases[alias]["OPTIONS"]["location"],
                    receipt,
                )

    def test_compatible(self):
        from storeroom import versions

        with self.settings(STOREROOM_PROVIDERS={"default": versions.Compatible}):
            self.assertEqual(versions.validate("default"), {"latest", "read"})
            row = reserve()
            with self.assertRaises(versions.Unsupported):
                native.begin("shop", row.pk, authorize=allow)
            from django.core.files.base import ContentFile

            d.write("shop", row.pk, ContentFile(b"signed"))
            publish(row)
            self.assertEqual(d.read_bytes("shop", "agreement", 1), b"signed")

    def test_resume(self):
        data = b"a" * native.CHUNK
        row = reserve(data=data + b"tail")
        key = ("shop", row.pk)
        native.begin(*key, authorize=allow)
        native.put(*key, 2, b"tail", authorize=allow)
        native.begin(*key, authorize=allow)
        self.assertEqual(native.status(*key, authorize=allow)[0][:2], (2, 4))
        with self.assertRaises(d.Conflict):
            native.complete(*key, authorize=allow)
        native.put(*key, 1, data, authorize=allow)
        v = native.complete(*key, authorize=allow)
        self.assertEqual(native.complete(*key, authorize=allow), v)
        self.client.put_object(
            Bucket="storeroom-test", Key=row.name, Body=b"replacement"
        )
        publish(row)
        with d.open_revision("shop", "agreement", 1) as source:
            self.assertEqual(source.read(), data + b"tail")

    def test_lost_ack(self):
        row = reserve()
        key = ("shop", row.pk)
        native.begin(*key, authorize=allow)
        native.put(*key, 1, b"signed", authorize=allow)
        with (
            patch("storeroom.models.Upload.save", side_effect=TimeoutError),
            self.assertRaises(TimeoutError),
        ):
            native.complete(*key, authorize=allow)
        native.complete(*key, authorize=allow)
        publish(row)

    def test_abort(self):
        key = ("shop", reserve().pk)
        with self.assertRaises(PermissionError):
            native.begin(*key, authorize=lambda *_: False)
        native.begin(*key, authorize=allow)
        with self.assertRaises(ValueError):
            native.put(*key, 0, b"signed", authorize=allow)
        with self.assertRaises(d.Conflict):
            d.cancel(*key)
        native.abort(*key, authorize=allow)
        with self.assertRaises(d.Conflict):
            native.status(*key, authorize=allow)

    def test_pinned_reuse(self):
        from django.core.files.base import ContentFile

        from storeroom import policies
        from storeroom.models import Upload

        first = reserve()
        d.write("shop", first.pk, ContentFile(b"signed"))
        publish(first)
        second = reserve("other", expected=1)
        with self.assertRaises(Upload.DoesNotExist):
            policies.reuse("else", second.pk, first.pk, authorize=allow)
        with self.assertRaises(PermissionError):
            policies.reuse(
                "shop",
                second.pk,
                first.pk,
                authorize=lambda doc, row: row.pk == second.pk,
            )
        policies.reuse("shop", second.pk, first.pk, authorize=allow)
        publish(second)
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.name, first.version), (second.name, second.version))

    def test_cross_provider_round_trip(self):
        from django.core.files.base import ContentFile

        from storeroom import policies

        row = reserve()
        d.write("shop", row.pk, ContentFile(b"signed"))
        publish(row)
        for alias in ("local", "default"):
            self.assertTrue(
                policies.migrate("shop", row.pk, alias, apply=True)["changed"]
            )
            self.assertEqual(d.read_bytes("shop", "agreement", 1), b"signed")

    def test_replaced_part_rejected_at_publication(self):
        row = reserve()
        key = ("shop", row.pk)
        native.begin(*key, authorize=allow)
        native.put(*key, 1, b"signed", authorize=allow)
        native.put(*key, 1, b"forged", authorize=allow)
        native.complete(*key, authorize=allow)
        with self.assertRaises(d.Unverified):
            publish(row)

    def test_trial_cleanup(self):
        from unittest.mock import Mock

        from experiments.m70.aws import remove_version

        client = Mock()
        client.head_object.return_value = {"VersionId": "one"}
        run = "b" * 32
        args = (client, "bucket", "123", run)
        key = f"storeroom-trial/{run}/" + "c" * 32
        with self.assertRaises(ValueError):
            remove_version(*args, key + "x", "one", apply=True)
        params = remove_version(*args, key, "one")
        client.delete_object.assert_not_called()
        remove_version(*args, key, "one", apply=True)
        client.delete_object.assert_called_once_with(**params)


@skipUnless(os.getenv("STOREROOM_S3"), "RustFS")
class ServerMultipart(TransactionTestCase):
    def test_provider_session(self):
        with self.settings(STOREROOM_VERSIONED_ALIASES=["default"]):
            block = b"x" * native.CHUNK
            row = reserve(data=block + b"tail")
            key = ("shop", row.pk)
            native.begin(*key, authorize=allow)
            native.put(*key, 2, b"tail", authorize=allow)
            self.assertEqual(native.status(*key, authorize=allow)[0][:2], (2, 4))
            native.put(*key, 1, block, authorize=allow)
            native.complete(*key, authorize=allow)
            publish(row)
            with d.open_revision("shop", "agreement", 1) as source:
                self.assertEqual(source.read(), block + b"tail")
