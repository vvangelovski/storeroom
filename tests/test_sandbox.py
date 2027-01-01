"""Offline transcript fixtures. Never create an SDK connection."""

from importlib.util import find_spec
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from ci import sandbox
from ci.drills import mounted

BUCKET = "storeroom-test-01234567"
PREFIX = "storeroom-trial/" + 32 * "a"
NAME = "storeroom/" + 32 * "b"
KEY = PREFIX + "/" + NAME


def fixture(provider="hetzner"):
    aws = provider == "aws"
    env = dict(
        PROVIDER=provider,
        TRIAL_BUCKET=BUCKET,
        TRIAL_OWNER="123456789012",
        TRIAL_TOKEN="fixture",
        TRIAL_REGION="eu-west-1" if aws else "fsn1",
        TRIAL_ENDPOINT="https://s3.eu-west-1.amazonaws.com"
        if aws
        else "https://fsn1.your-objectstorage.com",
        APPROVE=f"write/{provider}/{BUCKET}",
        WRITE="true",
        SCOPE_REVIEW="private-empty-least-privilege",
    )
    client = Mock()
    client.meta.endpoint_url = env["TRIAL_ENDPOINT"]
    client.get_bucket_versioning.return_value = {"Status": "Enabled"}
    client.get_bucket_acl.return_value = {
        "Owner": {"ID": env["TRIAL_OWNER"]},
        "Grants": [{"Grantee": {"ID": env["TRIAL_OWNER"], "Type": "CanonicalUser"}}],
    }
    client.get_object_lock_configuration.return_value = {"ObjectLockConfiguration": {}}
    client.list_object_versions.return_value = {"IsTruncated": False}
    client.list_multipart_uploads.return_value = {"IsTruncated": False}
    return env, client


class Sandbox(TestCase):
    def test_explicit_gate(self):
        env, c = fixture()
        for change in (
            dict(PROVIDER="aws"),
            dict(TRIAL_BUCKET="production"),
            dict(APPROVE=""),
            dict(WRITE="false"),
            dict(SCOPE_REVIEW=""),
            dict(TRIAL_ENDPOINT="https://fsn1.your-objectstorage.com.evil"),
            dict(TRIAL_REGION="unknown"),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                sandbox.preflight(c, env | change, PREFIX)
        self.assertFalse(c.mock_calls)

    def test_endpoint_and_scope(self):
        env, c = fixture()
        sandbox.preflight(c, env, PREFIX)
        guard = c.meta.events.register.call_args.args[1]
        url = env["TRIAL_ENDPOINT"] + "/" + BUCKET + "/" + KEY
        guard(Mock(method="PUT", url=url))
        guard(Mock(method="DELETE", url=url + "?versionId=v"))
        for method, path in [
            ("GET", url.replace("fsn1", "nbg1")),
            ("PUT", url + "/x"),
            ("PUT", url.replace(BUCKET, "production")),
            ("DELETE", url),
            ("POST", url),
        ]:
            with self.assertRaises(ValueError):
                guard(Mock(method=method, url=path))
        env.update(WRITE="false", APPROVE="inspect/hetzner/" + BUCKET)
        sandbox.preflight(c, env, PREFIX)
        with self.assertRaises(ValueError):
            c.meta.events.register.call_args.args[1](Mock(method="PUT", url=url))

    def test_refusals(self):
        for method, response in [
            ("get_bucket_acl", {"Owner": {"ID": "unknown"}, "Grants": []}),
            ("get_bucket_versioning", {"Status": "Suspended"}),
            (
                "get_object_lock_configuration",
                {"ObjectLockConfiguration": {"Rule": {"DefaultRetention": True}}},
            ),
            ("list_object_versions", {"IsTruncated": True}),
            ("list_object_versions", {"IsTruncated": False, "Versions": [{}]}),
            ("list_object_versions", {"IsTruncated": False, "DeleteMarkers": [{}]}),
            ("list_multipart_uploads", {"IsTruncated": False, "Uploads": [{}]}),
        ]:
            env, c = fixture()
            getattr(c, method).return_value = response
            with self.subTest(method=method), self.assertRaises(RuntimeError):
                sandbox.preflight(c, env, PREFIX)
            c.delete_object.assert_not_called()

    @skipUnless(find_spec("boto3"), "S3 extra")
    def test_aws(self):
        env, c = fixture("aws")
        flags = dict.fromkeys(
            [
                "BlockPublicAcls",
                "IgnorePublicAcls",
                "BlockPublicPolicy",
                "RestrictPublicBuckets",
            ],
            True,
        )
        c.get_public_access_block.return_value = {
            "PublicAccessBlockConfiguration": flags
        }
        sandbox.preflight(c, env, PREFIX)
        c.get_bucket_versioning.assert_called_once_with(
            Bucket=BUCKET, ExpectedBucketOwner=env["TRIAL_OWNER"]
        )
        flags["BlockPublicPolicy"] = False
        with self.assertRaises(RuntimeError):
            sandbox.preflight(c, env, PREFIX)
        with self.assertRaises(ValueError):
            sandbox.target(env | dict(TRIAL_TOKEN=""))

    def test_exact_cleanup(self):
        _, c = fixture()
        row = dict(Key=KEY, VersionId="v")
        receipt = dict(name=NAME, version="v")
        for rows in [
            [],
            [row, row],
            [row | dict(Key="other")],
            [row | dict(VersionId="changed")],
        ]:
            c.list_object_versions.return_value = dict(IsTruncated=False, Versions=rows)
            with self.assertRaises(RuntimeError):
                sandbox.cleanup(c, BUCKET, PREFIX, receipt)
        c.delete_object.assert_not_called()
        full = dict(IsTruncated=False, Versions=[row])
        c.list_object_versions.side_effect = [full, dict(IsTruncated=False)]
        sandbox.cleanup(c, BUCKET, PREFIX, receipt)
        c.delete_object.assert_called_once_with(Bucket=BUCKET, Key=KEY, VersionId="v")
        c.list_object_versions.side_effect = [full, full]
        with self.assertRaises(RuntimeError):
            sandbox.cleanup(c, BUCKET, PREFIX, receipt)

    def test_no_mount_fallback(self):
        from pathlib import Path

        with self.assertRaises(ValueError):
            mounted(Path("."))
        with (
            patch("sys.stderr"),
            patch("ci.drills.os.getenv", return_value=None),
            patch("sys.argv", ["drills", "mounted"]),
            self.assertRaises(SystemExit),
        ):
            from ci.drills import main

            main()

    def test_ambiguous_migration_receipt(self):
        row = dict(storage="backup", name=NAME, version="one")
        with self.assertRaises(ValueError):
            sandbox.peer_receipt(dict(replicas=[row, row | dict(version="two")]))

    def test_mount_checks(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as parent:
            directory = Path(parent) / "private"
            directory.mkdir(mode=0o700)
            with self.assertRaises(ValueError):
                mounted(directory)
            with patch.object(Path, "is_mount", return_value=True):
                self.assertEqual(mounted(directory), directory)
                (directory / "occupied").touch()
                with self.assertRaises(ValueError):
                    mounted(directory)
