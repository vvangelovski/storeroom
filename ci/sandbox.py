"""Release-only S3 controls. No SDK discovery or network at import time."""

import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


def load_json(path):
    def unique(pairs):
        values = dict(pairs)
        if len(values) != len(pairs):
            raise ValueError("Ambiguous JSON fields")
        return values

    return json.loads(Path(path).read_bytes(), object_pairs_hook=unique)


def gate(env):
    kind = env["PROVIDER"]
    bucket = env["TRIAL_BUCKET"]
    mode = env.get("WRITE", "false")
    if kind not in {"aws", "hetzner", "azure", "gcs", "r2"} or mode not in {
        "true",
        "false",
    }:
        raise ValueError("Invalid trial")
    if not re.fullmatch(r"storeroom-test-[a-z0-9]{8,32}", bucket):
        raise ValueError("Dedicated sandbox required")
    action = "write" if mode == "true" else "inspect"
    if (
        env.get("APPROVE") != f"{action}/{kind}/{bucket}"
        or env.get("SCOPE_REVIEW") != "private-empty-least-privilege"
    ):
        raise ValueError("Review and approve the exact sandbox")
    return mode == "true"


def target(env):
    kind, region = env["PROVIDER"], env["TRIAL_REGION"]
    if kind == "aws" and re.fullmatch(
        r"(us|eu|ap|ca|sa|af|me|il|mx)-(central|north|south|east|west|northeast|northwest|southeast|southwest)-[1-9]",
        region,
    ):
        if not re.fullmatch("[0-9]{12}", env["TRIAL_OWNER"]) or not env.get(
            "TRIAL_TOKEN"
        ):
            raise ValueError("Temporary AWS session and owner required")
        endpoint = f"https://s3.{region}.amazonaws.com"
    elif kind == "hetzner" and region in {"fsn1", "nbg1", "hel1"}:
        endpoint = f"https://{region}.your-objectstorage.com"
    else:
        raise ValueError("Unexpected provider or region")
    if env.get("TRIAL_ENDPOINT") != endpoint:
        raise ValueError("Unexpected endpoint")
    return endpoint


def inventory(client, bucket, owner=None):
    args = {"ExpectedBucketOwner": owner} if owner else {}
    versions = client.list_object_versions(Bucket=bucket, MaxKeys=3, **args)
    uploads = client.list_multipart_uploads(Bucket=bucket, MaxUploads=1, **args)
    if (
        versions.get("IsTruncated") is not False
        or uploads.get("IsTruncated") is not False
        or versions.get("DeleteMarkers", []) != []
        or uploads.get("Uploads", []) != []
        or not isinstance(versions.get("Versions", []), list)
    ):
        raise RuntimeError("Incomplete or unexpected inventory")
    return versions.get("Versions", [])


def preflight(client, env, prefix):
    write = gate(env)
    if not re.fullmatch(r"storeroom-trial/[0-9a-f]{32}", prefix):
        raise ValueError("Invalid run prefix")
    endpoint = target(env)
    bucket = env["TRIAL_BUCKET"]
    if client.meta.endpoint_url != endpoint:
        raise ValueError("Endpoint mismatch")

    def restrict(request, **kwargs):
        url = urlsplit(request.url)
        if f"{url.scheme}://{url.netloc}" != endpoint:
            raise ValueError("Refusing redirected endpoint")
        if url.path.split("/")[1:2] != [bucket]:
            raise ValueError("Unexpected bucket")
        if request.method not in {"GET", "HEAD"}:
            if not write or not re.fullmatch(
                f"/{bucket}/{prefix}/storeroom/[0-9a-f]{{32}}", url.path
            ):
                raise ValueError("Outside approved run")
            if request.method == "PUT" and not url.query:
                return
            if request.method == "DELETE" and parse_qs(url.query).get("versionId"):
                return
            raise ValueError("Unexpected mutation")

    client.meta.events.register("before-send.s3", restrict)
    if env["PROVIDER"] == "aws":
        from experiments.m70.aws import check

        check(client, bucket, env["TRIAL_OWNER"])
    else:
        if client.get_bucket_versioning(Bucket=bucket).get("Status") != "Enabled":
            raise RuntimeError("Require versioning")
        acl = client.get_bucket_acl(Bucket=bucket)
        owner = acl["Owner"]["ID"]
        grants = acl["Grants"]
        if (
            not owner
            or owner != env.get("TRIAL_OWNER")
            or not grants
            or any(
                g["Grantee"].get("ID") != owner
                or g["Grantee"].get("Type") != "CanonicalUser"
                for g in grants
            )
        ):
            raise RuntimeError("Owner-only ACL required")
        try:
            lock = client.get_object_lock_configuration(Bucket=bucket)
        except client.exceptions.ClientError as exc:
            if exc.response["Error"]["Code"] != "ObjectLockConfigurationNotFoundError":
                raise
        else:
            if lock.get("ObjectLockConfiguration", {}).get("Rule"):
                raise RuntimeError("Default retention")
    if (
        inventory(
            client, bucket, env["TRIAL_OWNER"] if env["PROVIDER"] == "aws" else None
        )
        != []
    ):
        raise RuntimeError("Empty sandbox required")


def cleanup(client, bucket, prefix, receipt):
    key = prefix + "/" + receipt["name"]
    version = receipt["version"]
    if (
        not re.fullmatch(r"storeroom-trial/[0-9a-f]{32}/storeroom/[0-9a-f]{32}", key)
        or not version
        or version == "null"
    ):
        raise ValueError("Invalid receipt")
    rows = inventory(client, bucket)
    if len(rows) != 1 or rows[0]["Key"] != key or rows[0]["VersionId"] != version:
        raise RuntimeError("Unexpected versions")
    client.delete_object(Bucket=bucket, Key=key, VersionId=version)
    if inventory(client, bucket) != []:
        raise RuntimeError("Cleanup incomplete")


def peer_receipt(report):
    """Promotion records both old locations and may repeat the copy on rollback."""
    copies = set()
    for row in report["replicas"]:
        if row["storage"] == "backup":
            copies.add((row["name"], row["version"]))
        elif row != report["primary"]:
            raise ValueError("Unexpected source receipt")
    if len(copies) != 1:
        raise ValueError("Ambiguous destination")
    name, version = copies.pop()
    return dict(storage="backup", name=name, version=version)
