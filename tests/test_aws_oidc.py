"""Offline role and version inventory transcripts."""

import io
import json
from contextlib import redirect_stdout
from importlib.util import find_spec
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from ci import aws

ENV = dict(
    aws.EXPECTED,
    GITHUB_RUN_ID="42",
    GITHUB_RUN_ATTEMPT="1",
    ACTIONS_ID_TOKEN_REQUEST_URL="https://test.actions.githubusercontent.com/request?x=1",
    ACTIONS_ID_TOKEN_REQUEST_TOKEN="fixture",
    SCOPE_REVIEW="private-empty-least-privilege",
    APPROVE="inspect/aws/" + aws.BUCKET,
)
WRITE = dict(
    ENV,
    APPROVE="write/aws/" + aws.BUCKET,
    WRITE="true",
    SESSION_KEY="ASIA" + "X" * 16,
    SESSION_SECRET="fake-secret",
    SESSION_TOKEN="fake-session",
)
KEY = "storeroom-trial/" + "a" * 32 + "/storeroom/" + "a" * 32
DATA = ("qualification " + KEY).encode()
ROW = dict(Key=KEY, VersionId="version", IsLatest=True, ETag='"abc"', Size=len(DATA))
EMPTY = dict(IsTruncated=False)
FULL = dict(EMPTY, Versions=[ROW])


class Role(TestCase):
    def test_gate(self):
        self.assertFalse(aws.validate(ENV))
        self.assertTrue(aws.validate(WRITE))
        for key in (
            *ENV,
            "AWS_PROFILE",
            "AWS_ENDPOINT_URL",
            "TRIAL_ACCESS_KEY",
            "TRIAL_TOKEN",
            "PEER_PROVIDER",
            "HTTPS_PROXY",
            "AWS_ACCESS_KEY_ID",
            "AWS_WEB_IDENTITY_TOKEN_FILE",
            "RUNNER_DEBUG",
        ):
            bad = ENV.copy()
            if key in bad:
                del bad[key]
            else:
                bad[key] = "other"
            with self.subTest(key=key), self.assertRaises((ValueError, KeyError)):
                aws.validate(bad)
        for key in aws.EXPECTED:
            with self.assertRaises(ValueError):
                aws.validate(ENV | {key: "other"})
        with self.assertRaises(ValueError):
            aws.validate(ENV | {"WRITE": "true"})

    @skipUnless(find_spec("django"), "Django")
    def test_generic_refused(self):
        from ci import provider

        with patch.dict("os.environ", WRITE, clear=True), self.assertRaises(ValueError):
            provider.run()

    @skipUnless(find_spec("boto3"), "S3 extra")
    def test_session(self):
        with patch("boto3.Session") as session:
            for k in aws.SESSION:
                with self.assertRaises(ValueError):
                    aws.connect(WRITE | {k: ""})
            with self.assertRaises(ValueError):
                aws.connect(WRITE | {"SESSION_KEY": "AKIA" + "X" * 16})
            session.assert_not_called()
            identity = session.return_value.client.return_value.get_caller_identity
            good = dict(
                Account=aws.OWNER,
                Arn=f"arn:aws:sts::{aws.OWNER}:assumed-role/{aws.ROLE}/storeroom-42-1",
            )
            for key in good:
                identity.return_value = good | {key: "other"}
                with self.assertRaises(ValueError):
                    aws.connect(WRITE)
            identity.return_value = good
            aws.connect(WRITE)
            self.assertEqual(
                session.call_args.kwargs["aws_session_token"], WRITE["SESSION_TOKEN"]
            )


@skipUnless(find_spec("boto3") and find_spec("django"), "S3 extra")
class Trial(TestCase):
    def setUp(self):
        self.enterContext(patch("ci.aws.uuid4", return_value=Mock(hex="a" * 32)))
        self.enterContext(patch("experiments.m70.aws.check"))
        self.output = self.enterContext(redirect_stdout(io.StringIO()))

    def client(self, *inventory):
        c = Mock()
        c.meta.endpoint_url = aws.ENDPOINT
        c.list_object_versions.side_effect = inventory
        c.list_multipart_uploads.return_value = EMPTY
        c.put_object.return_value = dict(VersionId="version", ETag=ROW["ETag"])
        c.get_object.return_value = dict(
            VersionId="version",
            ETag=ROW["ETag"],
            ContentLength=len(DATA),
            Body=io.BytesIO(DATA),
        )
        c.delete_object.return_value = dict(VersionId="version")
        return c

    def test_inspection(self):
        c = self.client(EMPTY)
        aws.probe(c, WRITE | ENV | {"WRITE": "false"})
        c.put_object.assert_not_called()
        c.delete_object.assert_not_called()

    def test_cleanup(self):
        c = self.client(EMPTY, FULL, FULL, EMPTY)
        aws.probe(c, WRITE)
        self.assertEqual(c.put_object.call_args.kwargs["IfNoneMatch"], "*")
        c.delete_object.assert_called_once_with(
            Bucket=aws.BUCKET,
            ExpectedBucketOwner=aws.OWNER,
            Key=KEY,
            VersionId="version",
            IfMatch=ROW["ETag"],
        )
        self.assertIn("verified-clean", self.output.getvalue())
        guard = c.meta.events.register.call_args.args[1]
        url = aws.ENDPOINT + "/" + aws.BUCKET + "/" + KEY
        for query in ("", "?versionId=other", "?versionId=version&versionId=other"):
            with self.assertRaises(ValueError):
                guard(Mock(method="DELETE", url=url + query))
        guard(Mock(method="DELETE", url=url + "?versionId=version"))
        with self.assertRaises(ValueError):
            guard(Mock(method="DELETE", url=url + "?versionId=version"))

    def test_race(self):
        for drift in (
            EMPTY,
            dict(FULL, Versions=[ROW, ROW]),
            dict(FULL, IsTruncated=True),
            dict(FULL, DeleteMarkers=[{}]),
            *(dict(FULL, Versions=[ROW | {k: "other"}]) for k in ROW),
        ):
            c = self.client(EMPTY, FULL, drift)
            with self.assertRaises(RuntimeError):
                aws.probe(c, WRITE)
            c.delete_object.assert_not_called()
        c = self.client(FULL)
        with self.assertRaises(RuntimeError):
            aws.probe(c, WRITE)
        c.put_object.assert_not_called()

    def test_partial(self):
        for phase in ("write", "version", "read", "content", "delete", "residual"):
            c = self.client(EMPTY, FULL, FULL, FULL)
            if phase == "write":
                c.put_object.side_effect = TimeoutError()
            if phase == "version":
                c.put_object.return_value["VersionId"] = "null"
            if phase == "read":
                c.get_object.side_effect = TimeoutError()
            if phase == "content":
                c.get_object.return_value["Body"] = io.BytesIO(b"wrong")
            if phase == "delete":
                c.delete_object.side_effect = TimeoutError()
            with self.assertRaises((TimeoutError, ValueError, RuntimeError)):
                aws.probe(c, WRITE)
            if phase not in {"delete", "residual"}:
                c.delete_object.assert_not_called()
            report = self.output.getvalue()
            self.assertNotIn("verified-clean", report)
            self.assertNotIn("fake-", report)
            last = json.loads(report.splitlines()[-1])
            self.assertEqual(last["key"], KEY)
            self.assertEqual(
                last["version"], None if phase in {"write", "version"} else "version"
            )
