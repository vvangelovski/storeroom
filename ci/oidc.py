"""Shared pre-authentication checks for the manual workflow."""

import re
from urllib.parse import parse_qsl, urlsplit

from ci.sandbox import gate

REPO = "vvangelovski/storeroom"
REF = "refs/heads/main"
CONTEXT = dict(
    GITHUB_REPOSITORY=REPO,
    GITHUB_REF=REF,
    GITHUB_EVENT_NAME="workflow_dispatch",
    GITHUB_WORKFLOW_REF=f"{REPO}/.github/workflows/providers.yml@{REF}",
)


def validate(env, expected):
    if any(env.get(k) != v for k, v in expected.items()):
        raise ValueError("Unexpected job")
    for key in env:
        name = key.upper()
        # configure-aws-credentials can clear old variables by exporting empty strings.
        if (
            key in {"AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"}
            and env[key] == ""
        ):
            continue
        if key in expected or (
            name == "AWS_EC2_METADATA_DISABLED" and env[key] == "true"
        ):
            continue
        if (
            name.startswith(
                (
                    "AWS_",
                    "GOOGLE_",
                    "GCLOUD_",
                    "CLOUDSDK_",
                    "GCE_",
                    "STORAGE_",
                    "PEER_",
                    "TRIAL_",
                    "BOTO_",
                    "GCP_",
                )
            )
            or "ENDPOINT" in name
            or name.endswith("_PROXY")
            or name
            in {
                "RUNNER_DEBUG",
                "REQUESTS_CA_BUNDLE",
                "CURL_CA_BUNDLE",
                "NODE_EXTRA_CA_CERTS",
                "SSL_CERT_FILE",
            }
        ):
            raise ValueError("Ambient configuration refused")
    base = env.get("ACTIONS_ID_TOKEN_REQUEST_URL", "")
    if (
        not env.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN", "").strip()
        or not base.isascii()
        or not base.isprintable()
        or not re.fullmatch(
            r"https://[a-z0-9.-]+\.actions\.githubusercontent\.com/[^?#\s]+\?[^#\s]+",
            base,
        )
        or any(
            k.lower() == "audience"
            for k, _ in parse_qsl(urlsplit(base).query, keep_blank_values=True)
        )
    ):
        raise ValueError("Unexpected identity source")
    return gate(env)
