import io
import json
from contextlib import redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch
from urllib.parse import quote

from ci import gcs

ENV = dict(
    gcs.EXPECTED,
    ACTIONS_ID_TOKEN_REQUEST_URL="https://test.actions.githubusercontent.com/request?x=1",
    ACTIONS_ID_TOKEN_REQUEST_TOKEN="fixture",
    APPROVE="inspect/gcs/" + gcs.BUCKET,
    SCOPE_REVIEW="private-empty-least-privilege",
)
PREFIX = "storeroom-trial/" + "a" * 32


class Federation(TestCase):
    def test_gate(self):
        self.assertFalse(gcs.validate(ENV))
        without_review = ENV.copy()
        without_review.pop("SCOPE_REVIEW")
        with self.assertRaises(ValueError):
            gcs.validate(without_review)
        self.assertTrue(
            gcs.validate(dict(ENV, WRITE="true", APPROVE="write/gcs/" + gcs.BUCKET))
        )
        for key in [
            *(key for key in ENV if key != "ACTIONS_ID_TOKEN_REQUEST_TOKEN"),
            "WRITE",
            "GOOGLE_APPLICATION_CREDENTIALS",
            "STORAGE_EMULATOR_HOST",
            "TRIAL_ENDPOINT",
            "HTTPS_PROXY",
        ]:
            with self.assertRaises(ValueError):
                gcs.validate(dict(ENV, **{key: "other"}))

    @skipUnless(
        find_spec("yaml") and Path(".github/workflows/providers.yml").exists(),
        "workflow checkout and PyYAML",
    )
    def test_workflow(self):
        import yaml

        doc = yaml.load(
            Path(".github/workflows/providers.yml").read_text(), Loader=yaml.BaseLoader
        )
        self.assertEqual(list(doc["on"]), ["workflow_dispatch"])
        self.assertEqual(
            doc["on"]["workflow_dispatch"]["inputs"]["write"]["default"], "false"
        )
        self.assertEqual(doc["permissions"], {"contents": "read"})
        jobs = doc["jobs"]
        self.assertEqual(doc["name"], "Live provider qualification")
        self.assertEqual(set(jobs), {"probe", "aws", "gcs"})
        self.assertNotIn("permissions", jobs["probe"])
        for kind, pin in {
            "aws": "aws-actions/configure-aws-credentials@789683517d297d8e6dae7a179e3ab5483a61a739",
            "gcs": "google-github-actions/auth@9f7340860df7cdfaba9f643d21e26ff0024a5e77",
        }.items():
            self.assertNotIn(kind, jobs["probe"]["if"])
            job = jobs[kind]
            self.assertEqual(job["env"]["SCOPE_REVIEW"], "${{ vars.SCOPE_REVIEW }}")
            self.assertEqual(
                job["permissions"], {"contents": "read", "id-token": "write"}
            )
            self.assertEqual(job["environment"], "storeroom-" + kind)
            self.assertEqual(
                " ".join(job["if"].split()),
                "github.repository == 'vvangelovski/storeroom' && "
                "github.ref == 'refs/heads/main' && github.event_name == 'workflow_dispatch' && "
                "github.workflow_ref == 'vvangelovski/storeroom/.github/workflows/providers.yml@refs/heads/main' && "
                f"inputs.provider == '{kind}'",
            )
            checkout, setup = job["steps"][:2]
            self.assertEqual(
                checkout,
                {
                    "uses": "actions/checkout@v6",
                    "with": {"persist-credentials": "false"},
                },
            )
            self.assertEqual(setup["uses"], "actions/setup-python@v6")
            self.assertEqual(job["timeout-minutes"], "10")
            for forbidden in (
                "secrets.",
                "upload-artifact",
                "actions/cache",
                "credentials_json",
            ):
                self.assertNotIn(forbidden, str(job))
            _, _, gate, install, auth, probe = job["steps"]
            self.assertEqual(gate["run"], f"python -m ci.{kind} validate")
            self.assertIn("pip install --no-cache-dir", install["run"])
            self.assertEqual(auth["uses"], pin)
            self.assertEqual(probe["run"], f"python -m ci.{kind} probe")
            inputs = auth["with"]
            if kind == "aws":
                self.assertNotIn("aws-access-key-id", inputs)
                self.assertEqual(inputs["allowed-account-ids"], "512567336087")
                self.assertEqual(inputs["output-env-credentials"], "false")
                self.assertIn(
                    "steps.auth.outputs.aws-session-token",
                    probe["env"]["SESSION_TOKEN"],
                )
            else:
                self.assertEqual(inputs["export_environment_variables"], "false")
                self.assertEqual(inputs["cleanup_credentials"], "true")
                self.assertIn(
                    "steps.auth.outputs.credentials_file_path",
                    probe["env"]["ACTION_FILE"],
                )

    @skipUnless(find_spec("google"), "Google SDK")
    def test_action_file(self):
        try:
            from google.auth import identity_pool
        except ImportError:
            self.skipTest("Google auth")
        with (
            TemporaryDirectory() as root,
            patch.object(identity_pool.Credentials, "from_info") as factory,
        ):
            path = Path(root) / "gha-creds-ab.json"
            base = "https://test.actions.githubusercontent.com/request?x=1"
            env = dict(
                ENV,
                GITHUB_WORKSPACE=root,
                ACTION_FILE=str(path),
                ACTIONS_ID_TOKEN_REQUEST_URL=base,
                ACTIONS_ID_TOKEN_REQUEST_TOKEN="fixture",
            )
            aud = "//iam.googleapis.com/" + gcs.POOL
            config = dict(
                type="external_account",
                audience=aud,
                subject_token_type="urn:ietf:params:oauth:token-type:jwt",
                token_url="https://sts.googleapis.com/v1/token",
                service_account_impersonation_url=f"https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/{gcs.ACCOUNT}:generateAccessToken",
                credential_source=dict(
                    url=base + "&audience=" + quote("https:" + aud, safe=""),
                    headers={"Authorization": "Bearer fixture"},
                    format=dict(type="json", subject_token_field_name="value"),
                ),
            )
            for k in [*config, "private_key"]:
                path.write_text(json.dumps(dict(config, **{k: "wrong"})))
                with self.assertRaises(ValueError):
                    gcs.credentials(env)
            for source in (dict(url=base), dict(headers={}), dict(file="/tmp/other")):
                path.write_text(
                    json.dumps(
                        config
                        | {"credential_source": config["credential_source"] | source}
                    )
                )
                with self.assertRaises(ValueError):
                    gcs.credentials(env)
            factory.assert_not_called()
            path.write_text(json.dumps(config))
            self.assertIs(gcs.credentials(env), factory.return_value)

            factory.return_value = None
            with self.assertRaises(ValueError):
                gcs.credentials(env)

    def test_source(self):
        for url in (
            ENV["ACTIONS_ID_TOKEN_REQUEST_URL"] + "\x7f",
            "http://test.actions.githubusercontent.com/r?x=1",
            "https://other.invalid/r?x=1",
            ENV["ACTIONS_ID_TOKEN_REQUEST_URL"] + "&%61udience=other",
        ):
            with self.assertRaises(ValueError):
                gcs.validate(ENV | {"ACTIONS_ID_TOKEN_REQUEST_URL": url})
        with self.assertRaises(ValueError):
            gcs.validate(ENV | {"ACTIONS_ID_TOKEN_REQUEST_TOKEN": ""})

    def test_inventory_race(self):
        bucket = Mock()
        bucket.name = gcs.BUCKET
        blob = bucket.blob.return_value
        blob.name = PREFIX + "/probe"
        blob.generation = 7
        with patch("ci.gcs.uuid4", return_value=Mock(hex="a" * 32)):
            for rows in ([blob, blob], [Mock(generation=8)], []):
                bucket.list_blobs.side_effect = [[], rows]
                with (
                    redirect_stdout(io.StringIO()) as out,
                    self.assertRaises((ValueError, StopIteration)),
                ):
                    gcs.probe(bucket, True)
                self.assertEqual(
                    json.loads(out.getvalue().splitlines()[-1]), gcs.receipt(PREFIX, 7)
                )
        blob.delete.assert_not_called()

    def test_probe(self):
        bucket = Mock()
        bucket.name = gcs.BUCKET
        bucket.list_blobs.return_value = []
        with redirect_stdout(io.StringIO()):
            gcs.probe(bucket, False)
        bucket.blob.assert_not_called()
        bucket.list_blobs.return_value = [Mock()]
        with self.assertRaises(ValueError):
            gcs.probe(bucket, True)
        bucket.blob.assert_not_called()
        blob = bucket.blob.return_value
        blob.name = PREFIX + "/probe"
        blob.generation = 7
        blob.download_as_bytes.return_value = gcs.payload(PREFIX)
        with patch("ci.gcs.uuid4", return_value=Mock(hex="a" * 32)):
            for mode in ("ok", "drift", "lost"):
                bucket.list_blobs.side_effect = [[], [blob], [blob]]
                if mode == "lost":
                    blob.upload_from_string.side_effect = TimeoutError()
                if mode == "drift":
                    blob.download_as_bytes.return_value = b"other"
                with redirect_stdout(io.StringIO()) as out:
                    if mode == "ok":
                        gcs.probe(bucket, True)
                    else:
                        with self.assertRaises((ValueError, TimeoutError)):
                            gcs.probe(bucket, True)
                self.assertEqual(
                    json.loads(
                        [
                            line
                            for line in out.getvalue().splitlines()
                            if line.startswith("{")
                        ][-1]
                    ),
                    gcs.receipt(PREFIX, None if mode == "lost" else 7),
                )
        self.assertEqual(
            blob.upload_from_string.call_args.kwargs["if_generation_match"], 0
        )
        blob.delete.assert_not_called()

    def test_cleanup(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "manifest"
            path.write_text('{"generation":8,"generation":7}')
            with self.assertRaises(ValueError):
                gcs._load(path)

        record = gcs.receipt(PREFIX, 7)
        self.assertEqual(gcs.verify(record, PREFIX, [record]), "pending-operator")
        for inventory in [[], [record, record], [gcs.receipt(PREFIX, 8)]]:
            with self.assertRaises(ValueError):
                gcs.verify(record, PREFIX, inventory)
        for key in record:
            bad = dict(record, **{key: None})
            with self.assertRaises(ValueError):
                gcs.verify(bad, PREFIX, [bad])

    def test_replay_and_late_drift(self):
        bucket = Mock()
        bucket.name = gcs.BUCKET
        blob = bucket.blob.return_value
        blob.name = PREFIX + "/probe"
        blob.generation = 7
        blob.download_as_bytes.return_value = b"qualification " + PREFIX.encode()
        with (
            patch("ci.gcs.uuid4", return_value=Mock(hex="a" * 32)),
            redirect_stdout(io.StringIO()) as out,
        ):
            bucket.list_blobs.side_effect = [[], [blob]]
            blob.upload_from_string.side_effect = TimeoutError
            with self.assertRaises(TimeoutError):
                gcs.probe(bucket, True)
            with self.assertRaises(ValueError):
                gcs.probe(bucket, True)
            blob.upload_from_string.assert_called_once_with(
                b"qualification " + PREFIX.encode(),
                if_generation_match=0,
                retry=None,
                checksum=None,
            )
            blob.upload_from_string.side_effect = None
            bucket.list_blobs.side_effect = [[], [blob], [blob, blob]]
            with self.assertRaises(ValueError):
                gcs.probe(bucket, True)
            blob.download_as_bytes.assert_called_once_with(
                if_generation_match=7, raw_download=True
            )
            blob.delete.assert_not_called()
            self.assertNotIn("readback verified", out.getvalue())
