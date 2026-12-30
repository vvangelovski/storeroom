"""Explicit, read-only by default. Requires an independent disposable sandbox."""

import argparse
import json
from uuid import uuid4

import boto3

from .s3 import measure


def check(client, bucket, owner):
    args = {"Bucket": bucket, "ExpectedBucketOwner": owner}
    if client.get_bucket_versioning(**args).get("Status") != "Enabled":
        raise RuntimeError("Bucket versioning required")
    try:
        lock = client.get_object_lock_configuration(**args)
    except client.exceptions.ClientError as exc:
        if exc.response["Error"]["Code"] != "ObjectLockConfigurationNotFoundError":
            raise
    else:
        if lock.get("ObjectLockConfiguration", {}).get("Rule"):
            raise RuntimeError("Refusing a default-retention bucket")
    protection = client.get_public_access_block(**args)[
        "PublicAccessBlockConfiguration"
    ]
    if not all(
        protection.get(k) is True
        for k in (
            "BlockPublicAcls",
            "IgnorePublicAcls",
            "BlockPublicPolicy",
            "RestrictPublicBuckets",
        )
    ):
        raise RuntimeError("All public access blocks required")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner", required=True)
    parser.add_argument("--region", required=True)
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--write", choices=["smoke", "benchmark"])
    args = parser.parse_args()
    client = boto3.client("s3", region_name=args.region)
    check(client, args.bucket, args.owner)
    print(
        json.dumps({"preflight": "passed", "mode": args.write or "read-only"}),
        flush=True,
    )
    if args.write:
        measure(
            client,
            args.bucket,
            args.region,
            location=f"storeroom-trial/{uuid4().hex}",
            rounds=1 if args.write == "smoke" else 12,
        )


if __name__ == "__main__":
    main()


def remove_version(client, bucket, owner, run, key, version, *, apply=False):
    """One reviewed manifest entry. Never enumerate or delete by prefix."""
    import re

    if (
        not re.fullmatch("[0-9a-f]{32}", run)
        or not re.fullmatch(f"storeroom-trial/{run}/(storeroom/)?[0-9a-f]{{32}}", key)
        or not version
        or version == "null"
    ):
        raise ValueError("Invalid trial identity")
    params = dict(Bucket=bucket, ExpectedBucketOwner=owner, Key=key, VersionId=version)
    if client.head_object(**params).get("VersionId") != version:
        raise ValueError("Version mismatch")
    if apply:
        client.delete_object(**params)
    return params
