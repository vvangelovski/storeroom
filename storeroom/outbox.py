"""Receiver-side publication identity. Requires no Django configuration."""

from collections.abc import Mapping


def publication_key(
    deployment: str, payload: Mapping[str, object]
) -> tuple[str, str, str, str]:
    """Stable receiver identity across redelivery and database sequence reuse."""
    tenant, token = payload["tenant"], payload["token"]
    if (
        not isinstance(deployment, str)
        or not deployment.strip()
        or not isinstance(tenant, str)
        or not tenant.strip()
        or not isinstance(token, str)
        or not token
        or payload["type"] != "revision.published"
    ):
        raise ValueError("Invalid publication identity")
    return deployment, tenant, "revision.published", token
