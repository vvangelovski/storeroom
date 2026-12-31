"""Canonical tenant evidence and additive hold reconciliation, independent of SQL."""

import json
from datetime import datetime
from typing import TypedDict


class HoldRecord(TypedDict):
    actor: str
    created: str
    released: str | None
    released_by: str


class RevisionRecord(TypedDict):
    key: str
    number: int
    digest: str
    storage: str
    name: str
    version: str
    withdrawn: str | None
    withdrawn_by: str
    retain_until: str | None
    locked_until: str | None
    holds: dict[str, HoldRecord]


class Snapshot(TypedDict):
    schema: int
    tenant: str
    revisions: dict[str, RevisionRecord]


def encode(data: Snapshot) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def plan(current: Snapshot, evidence: bytes) -> list[tuple[str, str, str, datetime]]:
    """Project additions onto a disposable snapshot and require exact equality."""
    missing = []
    try:
        expected = json.loads(evidence)
        for token, state in current["revisions"].items():
            for ref, item in expected["revisions"][token]["holds"].items():
                if ref in state["holds"]:
                    continue
                actor = item["actor"]
                created = datetime.fromisoformat(item["created"])
                if (
                    state["withdrawn"]
                    or item["released"] is not None
                    or item["released_by"] != ""
                    or created.utcoffset() is None
                    or any(
                        not isinstance(v, str) or not v.strip() or len(v) > 128
                        for v in (ref, actor)
                    )
                ):
                    raise ValueError("Cannot safely reinstate hold")
                missing.append((token, ref, actor, created))
                state["holds"][ref] = HoldRecord(
                    actor=actor,
                    created=created.isoformat(),
                    released=None,
                    released_by="",
                )
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise ValueError("Invalid or incomplete hold evidence") from exc
    if encode(current) != evidence:
        raise ValueError("Revision or protection history differs")
    return missing
