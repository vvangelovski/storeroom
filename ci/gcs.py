"""Protected manual probe and offline generation reconciliation."""

import hashlib
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from ci import oidc

BUCKET = "storeroom-test-gcp2027abc"
ACCOUNT = "storeroom-ci@storeroom-testing.iam.gserviceaccount.com"
POOL = "projects/297851441530/locations/global/workloadIdentityPools/storeroom-github/providers/github-actions"
EXPECTED = dict(
    **oidc.CONTEXT,
    PROVIDER="gcs",
    TRIAL_BUCKET=BUCKET,
    GCP_SERVICE_ACCOUNT=ACCOUNT,
    GCP_WORKLOAD_IDENTITY_PROVIDER=POOL,
)


def validate(env):
    return oidc.validate(env, EXPECTED)


def _load(path):
    def unique(pairs):
        values = dict(pairs)
        if len(values) != len(pairs):
            raise ValueError("Ambiguous JSON fields")
        return values

    return json.loads(Path(path).read_bytes(), object_pairs_hook=unique)


def credentials(env):
    write = validate(env)
    path = Path(env["ACTION_FILE"])
    if (
        path.parent != Path(env["GITHUB_WORKSPACE"])
        or not path.is_absolute()
        or path.resolve() != path
        or not re.fullmatch(r"gha-creds-[a-f0-9]+\.json", path.name)
    ):
        raise ValueError("Action output required")
    base = env["ACTIONS_ID_TOKEN_REQUEST_URL"]
    bearer = env["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]
    audience = "//iam.googleapis.com/" + POOL
    expected = dict(
        type="external_account",
        audience=audience,
        subject_token_type="urn:ietf:params:oauth:token-type:jwt",
        token_url="https://sts.googleapis.com/v1/token",
        service_account_impersonation_url=f"https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/{ACCOUNT}:generateAccessToken",
        credential_source=dict(
            url=base + "&audience=" + quote("https:" + audience, safe=""),
            headers={"Authorization": "Bearer " + bearer},
            format=dict(type="json", subject_token_field_name="value"),
        ),
    )
    if _load(path) != expected:
        raise ValueError("Unexpected federation configuration")
    from google.auth import identity_pool

    creds = identity_pool.Credentials.from_info(
        expected,
        scopes=[
            "https://www.googleapis.com/auth/devstorage.read_write"
            if write
            else "https://www.googleapis.com/auth/devstorage.read_only"
        ],
    )
    if creds is None:
        raise ValueError("Missing external account")
    return creds


def payload(prefix):
    return ("qualification " + prefix).encode()


def receipt(prefix, generation):
    data = payload(prefix)
    return dict(
        bucket=BUCKET,
        prefix=prefix,
        name=prefix + "/probe",
        generation=generation,
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        status="pending-operator",
    )


def verify(record, prefix, inventory):
    """Compare with independent inventory of all live and historical versions."""
    gen = record.get("generation")
    if (
        not re.fullmatch("storeroom-trial/[0-9a-f]{32}", prefix)
        or type(record.get("size")) is not int
        or type(gen) is not int
        or gen <= 0
        or record != receipt(prefix, gen)
        or inventory != [record]
        or type(inventory[0]["generation"]) is not int
        or type(inventory[0]["size"]) is not int
    ):
        raise ValueError("Stop and reconcile ownership")
    return "pending-operator"


def probe(bucket, write):
    if (
        bucket.name != BUCKET
        or next(iter(bucket.list_blobs(versions=True)), None) is not None
    ):
        raise ValueError("Empty version inventory required")
    prefix = "storeroom-trial/" + uuid4().hex
    if not write:
        print("inspect")
        return
    print("Trial prefix", prefix, flush=True)
    record = receipt(prefix, None)
    print(json.dumps(record), flush=True)
    blob = bucket.blob(record["name"])
    if blob.name != record["name"]:
        raise ValueError("Unexpected object")
    blob.upload_from_string(
        payload(prefix), if_generation_match=0, retry=None, checksum=None
    )
    gen = blob.generation
    if type(gen) is not int or gen <= 0:
        raise ValueError("Unknown generation")
    record["generation"] = gen
    print(json.dumps(record), flush=True)
    versions = iter(bucket.list_blobs(versions=True))
    item = next(versions)
    if (
        item.name != record["name"]
        or blob.name != record["name"]
        or type(item.generation) is not int
        or item.generation != gen
        or next(versions, None) is not None
        or blob.download_as_bytes(if_generation_match=gen, raw_download=True)
        != payload(prefix)
    ):
        raise ValueError("Generation drift")
    print("readback verified")


def main():
    match sys.argv[1:]:
        case ["verify", prefix, manifest, inventory]:
            print(
                verify(
                    _load(manifest),
                    prefix,
                    _load(inventory),
                )
            )
        case ["validate"]:
            validate(os.environ)
            if "ACTION_FILE" in os.environ:
                raise ValueError("Unexpected credentials")
        case ["probe"]:
            write = validate(os.environ)
            creds = credentials(os.environ)
            from google.cloud.storage import Client

            probe(
                Client(project="storeroom-testing", credentials=creds).bucket(BUCKET),
                write,
            )
        case _:
            raise ValueError("Unknown mode")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit(
            "Stopped. Preserve receipts and reconcile with owner."
        ) from None
