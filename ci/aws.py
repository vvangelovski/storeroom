"""One protected S3 trial with a single bounded conditional write."""

import json
import os
import re
import sys
from contextlib import closing
from hashlib import sha256
from urllib.parse import parse_qsl, urlsplit
from uuid import uuid4

from ci import oidc, sandbox

OWNER = "512567336087"
REGION = "eu-north-1"
ENDPOINT = f"https://s3.{REGION}.amazonaws.com"
BUCKET = "storeroom-test-aws2027abc"
ROLE = "StoreroomGitHubS3Test"
EXPECTED = dict(
    **oidc.CONTEXT,
    PROVIDER="aws",
    AWS_ROLE_ARN=f"arn:aws:iam::{OWNER}:role/{ROLE}",
    AWS_EC2_METADATA_DISABLED="true",
    TRIAL_BUCKET=BUCKET,
    TRIAL_OWNER=OWNER,
    TRIAL_REGION=REGION,
    TRIAL_ENDPOINT=ENDPOINT,
)
SESSION = ("SESSION_KEY", "SESSION_SECRET", "SESSION_TOKEN")


def validate(env):
    write = oidc.validate(env, EXPECTED)
    if not all(
        re.fullmatch("[1-9][0-9]{0,19}", env.get(k, ""))
        for k in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT")
    ):
        raise ValueError("Invalid run")
    return write


def connect(env):
    from boto3 import Session
    from botocore.config import Config

    validate(env)
    if not all(env.get(k, "").strip() for k in SESSION) or not re.fullmatch(
        "ASIA[A-Z0-9]{16}", env["SESSION_KEY"]
    ):
        raise ValueError("Missing action session")
    session = Session(
        aws_access_key_id=env["SESSION_KEY"],
        aws_secret_access_key=env["SESSION_SECRET"],
        aws_session_token=env["SESSION_TOKEN"],
        region_name=REGION,
    )
    config = Config(
        signature_version="s3v4",
        s3={"addressing_style": "path"},
        ignore_configured_endpoint_urls=True,
        retries={"total_max_attempts": 1},
        connect_timeout=5,
        read_timeout=10,
    )
    sts = session.client(
        "sts",
        endpoint_url=f"https://sts.{REGION}.amazonaws.com",
        config=config.merge(Config(signature_version="v4")),
    )
    caller = sts.get_caller_identity()
    name = f"storeroom-{env['GITHUB_RUN_ID']}-{env['GITHUB_RUN_ATTEMPT']}"
    if (
        caller["Account"] != OWNER
        or caller["Arn"] != f"arn:aws:sts::{OWNER}:assumed-role/{ROLE}/{name}"
    ):
        raise ValueError("Unexpected caller")
    return session.client("s3", endpoint_url=ENDPOINT, config=config)


def check_version(version):
    if (
        not isinstance(version, str)
        or not re.fullmatch(r"[a-zA-Z0-9._+/=-]{1,1024}", version)
        or version == "null"
    ):
        raise ValueError("Missing version")


def verify(record, prefix, inventory):
    """Compare a trial receipt with an independently normalized inventory."""
    key = record["key"]
    version = record["version"]
    check_version(version)
    if not re.fullmatch(r"storeroom-trial/[0-9a-f]{32}", prefix) or not re.fullmatch(
        prefix + "/storeroom/[0-9a-f]{32}", key
    ):
        raise ValueError("Unexpected trial")
    data = ("qualification " + key).encode()
    expected = dict(
        bucket=BUCKET,
        key=key,
        version=version,
        size=len(data),
        sha256=sha256(data).hexdigest(),
        status="pending-operator",
    )
    if (
        record != expected
        or type(record["size"]) is not int
        or inventory != dict(owner=OWNER, versions=[expected], markers=[], uploads=[])
        or type(inventory["versions"][0]["size"]) is not int
    ):
        raise ValueError("Stop and reconcile ownership")
    return "pending-operator"


def probe(client, env):
    write = validate(env)
    prefix = "storeroom-trial/" + uuid4().hex
    sandbox.preflight(client, dict(env, TRIAL_TOKEN=env["SESSION_TOKEN"]), prefix)
    if not write:
        print("inspect")
        return
    key = prefix + "/storeroom/" + uuid4().hex
    args = dict(Bucket=BUCKET, Key=key, ExpectedBucketOwner=OWNER)
    data = ("qualification " + key).encode()
    record = dict(
        bucket=BUCKET,
        key=key,
        version=None,
        size=len(data),
        sha256=sha256(data).hexdigest(),
        status="pending-operator",
    )
    print(json.dumps(record), flush=True)
    # Consume each mutation permission once, including on a lost response.
    armed = "PUT"

    def guard(request, **kwargs):
        nonlocal armed
        if request.method in {"GET", "HEAD"}:
            return
        url = urlsplit(request.url)
        query = parse_qsl(url.query, keep_blank_values=True)
        if (
            request.method != armed
            or url.path != "/" + BUCKET + "/" + key
            or query != ([] if armed == "PUT" else [("versionId", record["version"])])
        ):
            raise ValueError("Unexpected mutation")
        armed = None

    client.meta.events.register("before-send.s3", guard)
    put = client.put_object(**args, Body=data, IfNoneMatch="*")
    version = put.get("VersionId")
    check_version(version)
    record["version"] = version
    print(json.dumps(record), flush=True)
    etag = put["ETag"]
    if not isinstance(etag, str) or not etag.strip():
        raise ValueError("Missing ETag")

    def confirm():
        rows = sandbox.inventory(client, BUCKET, OWNER)
        if (
            len(rows) != 1
            or rows[0]["Key"] != key
            or rows[0]["VersionId"] != version
            or rows[0]["IsLatest"] is not True
            or rows[0]["Size"] != len(data)
            or rows[0]["ETag"] != etag
        ):
            raise RuntimeError("Inventory drift")

    confirm()
    pinned = dict(**args, VersionId=version, IfMatch=etag)
    result = client.get_object(**pinned)
    with closing(result["Body"]) as body:
        if (
            result["VersionId"] != version
            or result["ETag"] != etag
            or result["ContentLength"] != len(data)
            or body.read(len(data) + 1) != data
        ):
            raise RuntimeError("Readback mismatch")
    confirm()
    armed = "DELETE"
    deleted = client.delete_object(**pinned)
    if (
        deleted.get("VersionId") != version
        or deleted.get("DeleteMarker")
        or sandbox.inventory(client, BUCKET, OWNER) != []
    ):
        raise RuntimeError("Reconcile cleanup")
    print("verified-clean")


def main():
    if sys.argv[1:2] == ["verify"]:
        prefix, manifest, inventory = sys.argv[2:]
        print(verify(sandbox.load_json(manifest), prefix, sandbox.load_json(inventory)))
        return
    env = os.environ
    validate(env)
    if sys.argv[1:] == ["validate"] and not any(k in env for k in SESSION):
        return
    if sys.argv[1:] != ["probe"]:
        raise ValueError("Unexpected mode")
    probe(connect(env), env)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit(
            "Stopped. Preserve receipts and reconcile with owner."
        ) from None
