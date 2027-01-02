"""Offline role and version inventory transcripts."""

import io
import json
from contextlib import redirect_stderr, redirect_stdout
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
        )
        c.get_object.assert_called_once_with(
            **c.delete_object.call_args.kwargs, IfMatch=ROW["ETag"]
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

    def test_equivalent_etag_representation(self):
        inventory = dict(FULL, Versions=[ROW | {"ETag": "abc"}])
        c = self.client(EMPTY, inventory, inventory, EMPTY)
        c.get_object.return_value["ETag"] = "abc"
        aws.probe(c, WRITE)
        self.assertEqual(c.get_object.call_args.kwargs["IfMatch"], '"abc"')
        self.assertIn("verified-clean", self.output.getvalue())

    def test_malformed_or_changed_tag_stops_cleanup(self):
        for tag in ('"abc', '""abc""', "ABC", "*", "abc,def", None):
            c = self.client(EMPTY, FULL, FULL, EMPTY)
            c.get_object.return_value["ETag"] = tag
            with (
                self.assertRaises((ValueError, RuntimeError)),
                redirect_stderr(io.StringIO()),
            ):
                aws.probe(c, WRITE)
            c.delete_object.assert_not_called()

    def test_unsupported_delete_never_retries_by_key(self):
        from botocore.exceptions import ClientError

        c = self.client(EMPTY, FULL, FULL)
        c.delete_object.side_effect = ClientError(
            {"Error": {"Code": "NotImplemented"}}, "DeleteObject"
        )
        with self.assertRaises(ClientError), redirect_stderr(io.StringIO()) as errors:
            aws.probe(c, WRITE)
        self.assertIn("stage=delete-version reason=NotImplemented", errors.getvalue())
        c.delete_object.assert_called_once_with(
            Bucket=aws.BUCKET,
            ExpectedBucketOwner=aws.OWNER,
            Key=KEY,
            VersionId="version",
        )
        self.assertNotIn("verified-clean", self.output.getvalue())

    def test_sanitized_service_failure(self):
        from botocore.exceptions import ClientError

        for code, expected in (
            ("AccessDenied", "AccessDenied"),
            ("fake-secret", "service-error"),
        ):
            c = self.client(EMPTY, FULL, FULL)
            c.delete_object.side_effect = ClientError(
                {"Error": {"Code": code, "Message": "fake-secret"}}, "DeleteObject"
            )
            with (
                self.assertRaises(ClientError),
                redirect_stderr(io.StringIO()) as errors,
            ):
                aws.probe(c, WRITE)
            self.assertEqual(
                errors.getvalue().strip(),
                f"AWS probe failed: stage=delete-version reason={expected}",
            )
            c.delete_object.assert_called_once()
            self.assertNotIn("verified-clean", self.output.getvalue())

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

    def test_lost_reply_then_replay(self):
        c = self.client(EMPTY, FULL)
        c.put_object.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            aws.probe(c, WRITE)
        with self.assertRaises(RuntimeError):
            aws.probe(c, WRITE)
        c.put_object.assert_called_once()
        c.delete_object.assert_not_called()
        for method in (c.list_object_versions, c.list_multipart_uploads):
            for call in method.call_args_list:
                self.assertEqual(call.kwargs["ExpectedBucketOwner"], "512567336087")

    def test_incomplete_listing(self):
        for method, field in (
            ("list_object_versions", "DeleteMarkers"),
            ("list_multipart_uploads", "Uploads"),
        ):
            c = self.client(EMPTY, FULL, FULL, EMPTY)
            getattr(c, method).side_effect = [
                dict(EMPTY, **{field: None}),
                FULL,
                FULL,
                EMPTY,
            ]
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                aws.probe(c, WRITE)
            c.put_object.assert_not_called()

    def test_wrong_delete_reply(self):
        for reply in (
            {},
            {"VersionId": "other"},
            {"VersionId": "version", "DeleteMarker": True},
        ):
            c = self.client(EMPTY, FULL, FULL, EMPTY)
            c.delete_object.return_value = reply
            with self.assertRaises(RuntimeError):
                aws.probe(c, WRITE)
            c.delete_object.assert_called_once()
            self.assertNotIn("verified-clean", self.output.getvalue())


class Source(TestCase):
    def test_identity_source(self):
        for query in ("x=1&Aud%69ence=", "x=1\x00", "x=1&audience=other"):
            with self.subTest(query=query), self.assertRaises(ValueError):
                aws.validate(
                    dict(
                        ENV,
                        ACTIONS_ID_TOKEN_REQUEST_URL=ENV[
                            "ACTIONS_ID_TOKEN_REQUEST_URL"
                        ].split("?")[0]
                        + "?"
                        + query,
                    )
                )


class Reconciliation(TestCase):
    def test_inventory(self):
        from hashlib import sha256

        prefix = KEY.split("/storeroom/")[0]
        row = dict(
            bucket="storeroom-test-aws2027abc",
            key=KEY,
            version="v1",
            size=len(DATA),
            sha256=sha256(DATA).hexdigest(),
            status="pending-operator",
        )
        snapshot = dict(owner="512567336087", versions=[row], markers=[], uploads=[])
        self.assertEqual(aws.verify(row, prefix, snapshot), "pending-operator")
        for change in (
            dict(owner="unknown"),
            dict(versions=[]),
            dict(versions=[row, row]),
            dict(versions=[dict(row, version="v2")]),
            dict(markers=[KEY]),
            dict(uploads=[KEY]),
            dict(versions=[dict(row, size=float(len(DATA)))]),
        ):
            with self.assertRaises(ValueError):
                aws.verify(row, prefix, snapshot | change)
        for change in (
            dict(version=None),
            dict(version="null"),
            dict(version=""),
            dict(size=float(len(DATA))),
            dict(sha256="wrong"),
            dict(key=KEY.replace("a" * 32, "b" * 32)),
            dict(bucket="unknown"),
        ):
            bad = row | change
            with self.assertRaises(ValueError):
                aws.verify(bad, prefix, dict(snapshot, versions=[bad]))
